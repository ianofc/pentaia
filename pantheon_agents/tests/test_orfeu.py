"""Testes determinísticos ATENA para o agente ORFEU (Ouvidos & Voz — canal multimodal)."""

from __future__ import annotations

import io
import struct
import wave

import pytest

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.orfeu import (
    AudioMetadata,
    AudioSizeLimitError,
    InvalidWavError,
    OrfeuAgentProtocol,
    OrfeuAudioAgent,
    OrfeuAudioError,
    SpeechSynthesisResult,
    TranscriptionResult,
    classify_voice_intent,
    compute_pcm_rms_and_peak,
    generate_pcm_wav,
    resolve_voice_profile,
)


def _build_pcm_wav_with_width(samples: list[int], sample_width: int, sample_rate: int = 8000) -> bytes:
    """Auxiliar local para testar PCM 24-bit e 32-bit em `compute_pcm_rms_and_peak` e `inspect_wav`."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(sample_width)
        writer.setframerate(sample_rate)
        if sample_width == 3:
            raw = bytearray()
            for val in samples:
                unsigned = val & 0xFFFFFF
                raw.extend((unsigned & 0xFF, (unsigned >> 8) & 0xFF, (unsigned >> 16) & 0xFF))
            writer.writeframes(bytes(raw))
        elif sample_width == 4:
            writer.writeframes(struct.pack(f"<{len(samples)}i", *samples))
        else:
            raise ValueError("Use apenas sample_width 3 ou 4 neste helper.")
    return buf.getvalue()


def test_protocol_conformance_and_wav_inspection() -> None:
    agent = OrfeuAudioAgent()
    assert isinstance(agent, OrfeuAgentProtocol)

    tone_wav = generate_pcm_wav(
        duration_s=0.5,
        frequency_hz=440.0,
        sample_rate=16000,
        channels=1,
        amplitude=0.4,
        sample_width=2,
    )
    meta = agent.inspect_wav(tone_wav)
    assert isinstance(meta, AudioMetadata)
    assert meta.sample_rate == 16000
    assert meta.channels == 1
    assert meta.sample_width == 2
    assert meta.frame_count == 8000
    assert meta.duration_s == pytest.approx(0.5, abs=0.005)
    assert meta.is_silence is False
    assert meta.voice_activity_detected is True
    assert 0.20 < meta.rms < 0.35
    assert 0.35 < meta.peak <= 0.41
    assert meta.compression_type == "NONE"

    stereo_8bit = generate_pcm_wav(
        duration_s=0.25,
        frequency_hz=330.0,
        sample_rate=8000,
        channels=2,
        amplitude=0.5,
        sample_width=1,
    )
    stereo_meta = agent.inspect_wav(stereo_8bit)
    assert stereo_meta.channels == 2
    assert stereo_meta.sample_width == 1
    assert stereo_meta.sample_rate == 8000
    assert stereo_meta.duration_s == pytest.approx(0.25, abs=0.005)
    assert stereo_meta.is_silence is False

    silence_wav = generate_pcm_wav(duration_s=0.3, amplitude=0.0, sample_rate=16000)
    silence_meta = agent.inspect_wav(silence_wav)
    assert silence_meta.is_silence is True
    assert silence_meta.voice_activity_detected is False
    assert silence_meta.rms == 0.0
    assert silence_meta.peak == 0.0


def test_pcm_rms_supports_24bit_and_32bit_and_rejects_corrupted_wavs() -> None:
    agent = OrfeuAudioAgent(max_audio_bytes=4096, max_duration_s=1.0)

    wav_24 = _build_pcm_wav_with_width([0, 4194304, -4194304, 0] * 20, sample_width=3)
    meta_24 = agent.inspect_wav(wav_24)
    assert meta_24.sample_width == 3
    assert meta_24.is_silence is False
    assert meta_24.peak == pytest.approx(0.5, abs=0.01)

    wav_32 = _build_pcm_wav_with_width([0, 1073741824, -1073741824, 0] * 20, sample_width=4)
    meta_32 = agent.inspect_wav(wav_32)
    assert meta_32.sample_width == 4
    assert meta_32.is_silence is False
    assert meta_32.peak == pytest.approx(0.5, abs=0.01)

    assert compute_pcm_rms_and_peak(b"", 2) == (0.0, 0.0)
    with pytest.raises(InvalidWavError):
        compute_pcm_rms_and_peak(b"\x00\x01\x02", 2)

    with pytest.raises(InvalidWavError):
        agent.inspect_wav(b"")

    with pytest.raises(InvalidWavError):
        agent.inspect_wav(b"NOT_A_WAV_HEADER_AT_ALL_012345678901234567890123")

    oversized = generate_pcm_wav(duration_s=0.5, sample_rate=16000)
    assert len(oversized) > 4096
    with pytest.raises(AudioSizeLimitError):
        agent.inspect_wav(oversized)

    long_agent = OrfeuAudioAgent(max_audio_bytes=500_000, max_duration_s=0.4)
    too_long = generate_pcm_wav(duration_s=0.8, sample_rate=8000)
    with pytest.raises(AudioSizeLimitError):
        long_agent.inspect_wav(too_long)

    valid_small = generate_pcm_wav(duration_s=0.1, sample_rate=8000)
    truncated = valid_small[:-200]
    with pytest.raises(InvalidWavError):
        agent.inspect_wav(truncated)

    # Cabeçalho forjado declarando tamanho de dados muito superior ao buffer real
    forged = bytearray(valid_small)
    data_idx = forged.find(b"data")
    assert data_idx != -1
    struct.pack_into("<I", forged, data_idx + 4, 999_999_999)
    with pytest.raises((InvalidWavError, AudioSizeLimitError)):
        agent.inspect_wav(bytes(forged))


@pytest.mark.asyncio
async def test_listen_offline_fallback_and_silence_publish_events() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("orfeu.#", lambda ev: received.append(ev))

    agent = OrfeuAudioAgent()
    tone_wav = generate_pcm_wav(duration_s=0.4, frequency_hz=380.0, amplitude=0.35)

    result = await agent.listen(
        tone_wav,
        language="pt-BR",
        project_id="hemera-os",
        bus=bus,
        correlation_id="corr-orfeu-listen-001",
    )
    assert isinstance(result, TranscriptionResult)
    assert result.is_silence is False
    assert result.sanitized_pii is False
    assert result.language == "pt-BR"
    assert result.duration_s == pytest.approx(0.4, abs=0.005)
    assert 0.35 <= result.confidence <= 0.85
    assert "orfeu-offline" in result.text
    assert result.intent == "statement"

    silence_wav = generate_pcm_wav(duration_s=0.2, amplitude=0.0)
    silence_res = await agent.listen(
        silence_wav,
        language="pt-BR",
        project_id="hemera-os",
        bus=bus,
    )
    assert silence_res.is_silence is True
    assert silence_res.text == ""
    assert silence_res.confidence == 0.0
    assert silence_res.intent == "silence"

    assert len(received) == 2
    assert received[0].source == "orfeu"
    assert received[0].topic == "orfeu.audio.transcribed"
    assert received[0].project_id == "hemera-os"
    assert received[0].correlation_id == "corr-orfeu-listen-001"
    assert received[0].security.heimdall_verified is True
    assert received[0].payload["is_silence"] is False
    assert received[1].payload["is_silence"] is True


@pytest.mark.asyncio
async def test_listen_with_pluggable_async_transcriber_sanitizes_pii_and_detects_intent() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("orfeu.audio.transcribed", lambda ev: received.append(ev))

    async def fake_whisper(
        audio_bytes: bytes,
        metadata: AudioMetadata,
        language: str,
    ) -> tuple[str, float]:
        assert len(audio_bytes) > 44
        assert metadata.voice_activity_detected is True
        assert language == "pt-BR"
        return (
            "Alerta urgente! Cliente CPF 123.456.789-00 e email joao.silva@empresa.com.br precisa de bloqueio.",
            0.97,
        )

    agent = OrfeuAudioAgent(transcriber=fake_whisper)
    tone_wav = generate_pcm_wav(duration_s=0.3, frequency_hz=500.0, amplitude=0.3)

    result = await agent.listen(tone_wav, language="pt-BR", project_id="lyv", bus=bus)
    assert result.sanitized_pii is True
    assert "cpf" in result.pii_findings
    assert "email" in result.pii_findings
    assert "123.456.789-00" not in result.text
    assert "joao.silva@empresa.com.br" not in result.text
    assert "[REDACTED_CPF]" in result.text
    assert "[REDACTED_EMAIL]" in result.text
    assert result.confidence == pytest.approx(0.97, abs=0.001)
    assert result.intent == "alert"

    assert len(received) == 1
    ev = received[0]
    assert ev.security.heimdall_verified is True
    assert "123.456.789-00" not in ev.payload["text"]
    assert ev.payload["sanitized_pii"] is True
    assert ev.payload["intent"] == "alert"


@pytest.mark.asyncio
async def test_speak_synthesizes_valid_wav_sanitizes_pii_and_publishes_event() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("orfeu.voice.synthesized", lambda ev: received.append(ev))

    agent = OrfeuAudioAgent()
    raw_text = "Olá! Confirme o cadastro do CPF 987.654.321-11 no e-mail contato@pantheon.io."
    synth = await agent.speak(
        raw_text,
        voice_profile="zios_friendly",
        project_id="pantheon-io",
        bus=bus,
        correlation_id="corr-orfeu-speak-001",
    )

    assert isinstance(synth, SpeechSynthesisResult)
    assert synth.mime_type == "audio/wav"
    assert synth.voice_profile == "zios_friendly"
    assert synth.duration_s >= 0.25
    assert synth.text_length > 0
    assert synth.sanitized_pii is True
    assert "cpf" in synth.pii_findings
    assert "email" in synth.pii_findings

    # Validação real com o módulo padrão `wave`
    with wave.open(io.BytesIO(synth.audio_bytes), "rb") as reader:
        assert reader.getnchannels() == 1
        assert reader.getsampwidth() == 2
        assert reader.getframerate() == 16000
        assert reader.getnframes() > 0
        assert reader.getcomptype() == "NONE"

    # Inspeção pelo próprio ORFEU prova que o WAV sintetizado é audível (não-silencioso)
    meta = agent.inspect_wav(synth.audio_bytes)
    assert meta.is_silence is False
    assert meta.voice_activity_detected is True
    assert meta.duration_s == pytest.approx(synth.duration_s, abs=0.001)

    # Determinismo: mesma entrada gera exatamente os mesmos bytes; outro perfil gera onda diferente
    synth_repeat = await agent.speak(raw_text, voice_profile="zios_friendly")
    assert synth_repeat.audio_bytes == synth.audio_bytes

    synth_alert = await agent.speak(raw_text, voice_profile="heimdall_alert")
    assert synth_alert.audio_bytes != synth.audio_bytes
    assert synth_alert.voice_profile == "heimdall_alert"

    assert len(received) == 1
    ev = received[0]
    assert ev.source == "orfeu"
    assert ev.topic == "orfeu.voice.synthesized"
    assert ev.correlation_id == "corr-orfeu-speak-001"
    assert ev.security.heimdall_verified is True
    assert "987.654.321-11" not in ev.payload["text_preview"]
    assert "contato@pantheon.io" not in ev.payload["text_preview"]
    assert ev.payload["audio_size_bytes"] == len(synth.audio_bytes)


@pytest.mark.asyncio
async def test_speak_with_pluggable_synthesizer_and_roundtrip_listen() -> None:
    captured_inputs: list[tuple[str, str]] = []

    async def custom_tts(clean_text: str, profile: str) -> bytes:
        captured_inputs.append((clean_text, profile))
        return generate_pcm_wav(duration_s=0.35, frequency_hz=310.0, amplitude=0.32)

    agent = OrfeuAudioAgent(synthesizer=custom_tts)
    res = await agent.speak(
        "Ligar para (11) 99876-5432 agora.",
        voice_profile="perfil_custom_beta",
    )
    assert len(captured_inputs) == 1
    sent_text, sent_profile = captured_inputs[0]
    assert "99876-5432" not in sent_text
    assert "[REDACTED_PHONE]" in sent_text
    assert sent_profile == "perfil_custom_beta"
    assert res.duration_s == pytest.approx(0.35, abs=0.005)

    # Round-trip speak() -> listen() 100% offline
    listened = await agent.listen(res.audio_bytes, language="pt-BR")
    assert listened.is_silence is False
    assert listened.duration_s == pytest.approx(0.35, abs=0.005)

    # Validações de texto vazio, limite e synthesizer inválido
    with pytest.raises(OrfeuAudioError):
        await agent.speak("   ")

    short_limit_agent = OrfeuAudioAgent(max_text_length=10)
    with pytest.raises(OrfeuAudioError):
        await short_limit_agent.speak("Texto muito longo para o limite configurado")

    broken_synth_agent = OrfeuAudioAgent(synthesizer=lambda _t, _p: b"not-a-wav")
    with pytest.raises(InvalidWavError):
        await broken_synth_agent.speak("Teste de integridade do synthesizer")


def test_voice_intent_classification_and_custom_profile_resolution() -> None:
    assert classify_voice_intent("", is_silence=True) == "silence"
    assert classify_voice_intent("Como está o status do ZIOS?") == "question"
    assert classify_voice_intent("Execute a auditoria Heimdall agora") == "command"
    assert classify_voice_intent("Alerta crítico no barramento Mercúrio") == "alert"
    assert classify_voice_intent("Olá, bom dia equipe") == "greeting"
    assert classify_voice_intent("Relatório semanal concluído com sucesso.") == "statement"

    custom_a = resolve_voice_profile("mentor_rpg")
    custom_b = resolve_voice_profile("mentor_rpg")
    assert custom_a == custom_b
    assert custom_a.name == "mentor_rpg"
    assert 210.0 <= custom_a.base_freq_hz <= 400.0
