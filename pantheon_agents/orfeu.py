"""ORFEU — Ouvidos & Voz (Canal Multimodal de Áudio, Transcrição, Intenção de Voz e Síntese TTS).

Agente do ecossistema Pantheon IO responsável por:
- Inspeção segura offline de áudio WAV PCM via biblioteca padrão `wave` (duração,
  taxa de amostragem, canais, largura de amostra, RMS normalizado e detecção simples
  de atividade de voz / silêncio sem dependências externas).
- Transcrição plugável (`TranscriberFn`, síncrona ou assíncrona) com fallback
  determinístico offline, classificação de intenção de voz e sanitização LGPD/PII
  via `HeimdallSanitizer`.
- Síntese de voz plugável (`SynthesizerFn`, síncrona ou assíncrona) com fallback
  determinístico offline que gera áudio WAV PCM real (onda senoidal modulada suave,
  100% legível pelo módulo `wave`) após sanitização Heimdall.
- Publicação de eventos canônicos `PantheonEvent` no `MercurioEventBus` nos tópicos
  `orfeu.audio.transcribed` e `orfeu.voice.synthesized`.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import io
import math
import re
import struct
import wave
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import MercurioEventBus, PantheonEvent

VoiceIntent = Literal["silence", "question", "command", "alert", "greeting", "statement"]

DEFAULT_MAX_AUDIO_BYTES = 10 * 1024 * 1024  # 10 MiB
DEFAULT_MAX_DURATION_S = 300.0
DEFAULT_MAX_TEXT_LENGTH = 5000
DEFAULT_SILENCE_RMS_THRESHOLD = 0.015
DEFAULT_SAMPLE_RATE = 16000
MAX_WAV_CHANNELS = 8
MIN_WAV_HEADER_BYTES = 44


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _find_wav_data_chunk_size(raw_bytes: bytes) -> int | None:
    """Inspeciona os subchunks RIFF/WAVE para obter o tamanho declarado do subchunk `data`."""
    offset = 12
    total_len = len(raw_bytes)
    while offset + 8 <= total_len:
        chunk_id = raw_bytes[offset : offset + 4]
        chunk_size = struct.unpack_from("<I", raw_bytes, offset + 4)[0]
        if chunk_id == b"data":
            return int(chunk_size)
        # Chunks RIFF são alinhados a 2 bytes (word-aligned)
        step = 8 + chunk_size + (chunk_size % 2)
        if step <= 8:
            break
        offset += step
    return None


class OrfeuAudioError(ValueError):
    """Erro base de validação, inspeção ou síntese de áudio no agente ORFEU."""


class AudioSizeLimitError(OrfeuAudioError):
    """Levantado quando o buffer WAV ou sua duração excede os limites de segurança."""


class InvalidWavError(OrfeuAudioError):
    """Levantado quando os bytes informados não constituem um WAV PCM íntegro."""


@dataclass(frozen=True, slots=True)
class VoiceProfileSpec:
    """Parâmetros acústicos determinísticos para síntese offline de cada perfil de voz."""

    name: str
    base_freq_hz: float
    pitch_span_hz: float
    amplitude: float
    chars_per_second: float


VOICE_PROFILES: dict[str, VoiceProfileSpec] = {
    "zios_friendly": VoiceProfileSpec(
        name="zios_friendly",
        base_freq_hz=261.63,
        pitch_span_hz=72.0,
        amplitude=0.30,
        chars_per_second=18.0,
    ),
    "atena_analytical": VoiceProfileSpec(
        name="atena_analytical",
        base_freq_hz=329.63,
        pitch_span_hz=56.0,
        amplitude=0.28,
        chars_per_second=20.0,
    ),
    "heimdall_alert": VoiceProfileSpec(
        name="heimdall_alert",
        base_freq_hz=440.0,
        pitch_span_hz=92.0,
        amplitude=0.36,
        chars_per_second=22.0,
    ),
    "orfeu_calm": VoiceProfileSpec(
        name="orfeu_calm",
        base_freq_hz=220.0,
        pitch_span_hz=44.0,
        amplitude=0.26,
        chars_per_second=15.0,
    ),
    "neutral": VoiceProfileSpec(
        name="neutral",
        base_freq_hz=293.66,
        pitch_span_hz=50.0,
        amplitude=0.28,
        chars_per_second=17.0,
    ),
}

_ALERT_RE = re.compile(
    r"(?i)\b(?:alerta|urgente|emerg[eê]ncia|cr[ií]tico|bloqueio|ataque|perigo|invas[aã]o|"
    r"alert|urgent|emergency|critical|breach|danger)\b"
)
_QUESTION_PREFIX_RE = re.compile(
    r"(?i)^(?:como|qual|quais|onde|quando|por\s+que|porque|quem|quanto|quantos|quantas|"
    r"pode|poderia|existe|what|how|where|when|why|who|can|could|is|are)\b"
)
_COMMAND_PREFIX_RE = re.compile(
    r"(?i)^(?:execute|executa|rode|roda|abra|abre|feche|fecha|crie|cria|gere|gera|"
    r"ative|ativa|desative|desativa|pare|para|inicie|inicia|envie|envia|busque|busca|"
    r"audite|audita|escaneie|run|start|stop|create|delete|open|close|send|audit|scan)\b"
)
_GREETING_PREFIX_RE = re.compile(
    r"(?i)^(?:ol[aá]|oi|bom\s+dia|boa\s+tarde|boa\s+noite|e\s+a[ií]|salve|hello|hi|hey)\b"
)


class AudioMetadata(BaseModel):
    """Metadados acústicos e estruturais extraídos de um fluxo WAV PCM."""

    model_config = ConfigDict(extra="forbid")

    duration_s: float = Field(..., ge=0.0)
    sample_rate: int = Field(..., gt=0)
    channels: int = Field(..., ge=1, le=MAX_WAV_CHANNELS)
    sample_width: int = Field(..., ge=1, le=4)
    frame_count: int = Field(..., ge=0)
    rms: float = Field(..., ge=0.0, le=1.0)
    peak: float = Field(..., ge=0.0, le=1.0)
    is_silence: bool
    voice_activity_detected: bool
    size_bytes: int = Field(..., ge=0)
    compression_type: str = "NONE"


class TranscriptionResult(BaseModel):
    """Resultado estruturado da escuta/transcrição executada pelo agente ORFEU."""

    model_config = ConfigDict(extra="forbid")

    text: str
    language: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    duration_s: float = Field(..., ge=0.0)
    is_silence: bool
    sanitized_pii: bool
    pii_findings: list[str] = Field(default_factory=list)
    intent: VoiceIntent = "statement"
    metadata: AudioMetadata | None = None
    event_published: bool = False
    blocked: bool = False
    block_reasons: list[str] = Field(default_factory=list)


class SpeechSynthesisResult(BaseModel):
    """Resultado estruturado da síntese de voz (TTS) executada pelo agente ORFEU."""

    model_config = ConfigDict(extra="forbid", ser_json_bytes="base64")

    audio_bytes: bytes
    mime_type: str = "audio/wav"
    duration_s: float = Field(..., ge=0.0)
    voice_profile: str
    text_length: int = Field(..., ge=0)
    sanitized_pii: bool = False
    pii_findings: list[str] = Field(default_factory=list)
    sample_rate: int = Field(default=DEFAULT_SAMPLE_RATE, gt=0)
    event_published: bool = False
    blocked: bool = False
    block_reasons: list[str] = Field(default_factory=list)


TranscriptionOutput = str | tuple[str, float]
TranscriberFn = Callable[
    [bytes, AudioMetadata, str],
    TranscriptionOutput | Awaitable[TranscriptionOutput],
]
SynthesizerFn = Callable[
    [str, str],
    bytes | Awaitable[bytes],
]


@runtime_checkable
class OrfeuAgentProtocol(Protocol):
    """Interface formal do agente ORFEU (Ouvidos & Voz — canal multimodal de áudio)."""

    def inspect_wav(self, audio_bytes: bytes) -> AudioMetadata: ...

    async def listen(
        self,
        audio_bytes: bytes,
        *,
        language: str = "pt-BR",
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
    ) -> TranscriptionResult: ...

    async def speak(
        self,
        text: str,
        *,
        voice_profile: str = "zios_friendly",
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
    ) -> SpeechSynthesisResult: ...


def resolve_voice_profile(voice_profile: str) -> VoiceProfileSpec:
    """Resolve um perfil de voz conhecido ou deriva parâmetros determinísticos seguros."""
    if voice_profile is not None and not isinstance(voice_profile, str):
        raise OrfeuAudioError("voice_profile deve ser uma string.")
    clean = (voice_profile or "zios_friendly").strip()
    if not clean:
        return VOICE_PROFILES["zios_friendly"]
    key = clean.lower()
    if key in VOICE_PROFILES:
        return VOICE_PROFILES[key]

    digest = hashlib.sha256(key.encode("utf-8")).digest()
    base_freq = 210.0 + (digest[0] / 255.0) * 190.0
    pitch_span = 40.0 + (digest[1] / 255.0) * 60.0
    return VoiceProfileSpec(
        name=clean,
        base_freq_hz=round(base_freq, 2),
        pitch_span_hz=round(pitch_span, 2),
        amplitude=0.28,
        chars_per_second=18.0,
    )


def classify_voice_intent(text: str, *, is_silence: bool = False) -> VoiceIntent:
    """Classifica deterministicamente a intenção vocal de uma transcrição (PT-BR/EN)."""
    cleaned = text.strip()
    if is_silence or not cleaned:
        return "silence"
    if _ALERT_RE.search(cleaned):
        return "alert"
    if "?" in cleaned or _QUESTION_PREFIX_RE.search(cleaned):
        return "question"
    if _COMMAND_PREFIX_RE.search(cleaned):
        return "command"
    if _GREETING_PREFIX_RE.search(cleaned):
        return "greeting"
    return "statement"


def compute_pcm_rms_and_peak(frames: bytes, sample_width: int) -> tuple[float, float]:
    """Calcula RMS e pico normalizados em [0.0, 1.0] para frames PCM (8/16/24/32-bit)."""
    if sample_width not in {1, 2, 3, 4}:
        raise InvalidWavError(f"Largura de amostra PCM não suportada: {sample_width} bytes.")
    if not frames:
        return 0.0, 0.0
    if len(frames) % sample_width != 0:
        raise InvalidWavError(
            f"Buffer PCM desalinhado: {len(frames)} bytes não é múltiplo de {sample_width}."
        )

    sample_count = len(frames) // sample_width
    sum_squares = 0.0
    peak_abs = 0.0

    if sample_width == 1:
        max_amp = 128.0
        for byte_val in frames:
            norm = (byte_val - 128) / max_amp
            abs_norm = abs(norm)
            if abs_norm > peak_abs:
                peak_abs = abs_norm
            sum_squares += norm * norm
    elif sample_width == 2:
        max_amp = 32768.0
        for (sample,) in struct.iter_unpack("<h", frames):
            norm = sample / max_amp
            abs_norm = abs(norm)
            if abs_norm > peak_abs:
                peak_abs = abs_norm
            sum_squares += norm * norm
    elif sample_width == 3:
        max_amp = 8388608.0
        view = memoryview(frames)
        for offset in range(0, len(frames), 3):
            b0 = view[offset]
            b1 = view[offset + 1]
            b2 = view[offset + 2]
            raw_val = b0 | (b1 << 8) | (b2 << 16)
            if raw_val & 0x800000:
                raw_val -= 0x1000000
            norm = raw_val / max_amp
            abs_norm = abs(norm)
            if abs_norm > peak_abs:
                peak_abs = abs_norm
            sum_squares += norm * norm
    else:
        max_amp = 2147483648.0
        for (sample,) in struct.iter_unpack("<i", frames):
            norm = sample / max_amp
            abs_norm = abs(norm)
            if abs_norm > peak_abs:
                peak_abs = abs_norm
            sum_squares += norm * norm

    rms = math.sqrt(sum_squares / sample_count)
    return min(1.0, round(rms, 6)), min(1.0, round(peak_abs, 6))


def generate_pcm_wav(
    *,
    duration_s: float = 0.5,
    frequency_hz: float = 440.0,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = 1,
    amplitude: float = 0.3,
    sample_width: int = 2,
) -> bytes:
    """Gera um fluxo WAV PCM válido em memória (onda senoidal suave ou silêncio)."""
    if not _is_finite_number(duration_s) or float(duration_s) < 0.0:
        raise OrfeuAudioError("duration_s deve ser um número finito não-negativo.")
    if not _is_finite_number(frequency_hz) or float(frequency_hz) < 0.0:
        raise OrfeuAudioError("frequency_hz deve ser um número finito não-negativo.")
    if not _is_strict_int(sample_rate) or sample_rate <= 0:
        raise OrfeuAudioError("sample_rate deve ser um inteiro positivo.")
    if not _is_strict_int(channels) or not (1 <= channels <= MAX_WAV_CHANNELS):
        raise OrfeuAudioError(f"channels deve estar entre 1 e {MAX_WAV_CHANNELS}.")
    if not _is_strict_int(sample_width) or sample_width not in {1, 2}:
        raise OrfeuAudioError("generate_pcm_wav suporta sample_width 1 (8-bit) ou 2 (16-bit).")
    if not _is_finite_number(amplitude) or not (0.0 <= float(amplitude) <= 1.0):
        raise OrfeuAudioError("amplitude deve ser um número finito no intervalo [0.0, 1.0].")

    total_frames = int(round(float(duration_s) * sample_rate))
    fade_frames = min(int(sample_rate * 0.01), total_frames // 4) if total_frames > 0 else 0

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_writer:
        wav_writer.setnchannels(channels)
        wav_writer.setsampwidth(sample_width)
        wav_writer.setframerate(sample_rate)

        if total_frames == 0:
            wav_writer.writeframes(b"")
        elif float(amplitude) == 0.0:
            if sample_width == 1:
                raw_frames = bytes([128]) * (total_frames * channels)
            else:
                raw_frames = b"\x00\x00" * (total_frames * channels)
            wav_writer.writeframes(raw_frames)
        else:
            samples_per_frame: list[int] = []
            two_pi_f = 2.0 * math.pi * float(frequency_hz)
            max_int = 127.0 if sample_width == 1 else 32767.0
            amp_val = float(amplitude)

            for idx in range(total_frames):
                envelope = 1.0
                if fade_frames > 0:
                    if idx < fade_frames:
                        envelope = idx / fade_frames
                    elif idx >= total_frames - fade_frames:
                        envelope = (total_frames - 1 - idx) / fade_frames

                val = math.sin(two_pi_f * (idx / sample_rate)) * amp_val * envelope
                if sample_width == 1:
                    quantized = max(0, min(255, int(round(128.0 + val * max_int))))
                else:
                    quantized = max(-32768, min(32767, int(round(val * max_int))))

                for _ in range(channels):
                    samples_per_frame.append(quantized)

            if sample_width == 1:
                wav_writer.writeframes(bytes(samples_per_frame))
            else:
                wav_writer.writeframes(
                    struct.pack(f"<{len(samples_per_frame)}h", *samples_per_frame)
                )

    return buffer.getvalue()


def synthesize_offline_speech_wav(
    text: str,
    voice_profile: str = "zios_friendly",
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    min_duration_s: float = 0.25,
    max_duration_s: float = 12.0,
) -> bytes:
    """Sintetiza deterministicamente um sinal WAV PCM 16-bit mono suave a partir de texto."""
    if not isinstance(text, str):
        raise OrfeuAudioError("text deve ser uma string.")
    cleaned = text.strip()
    if not cleaned:
        raise OrfeuAudioError("Texto vazio não pode ser sintetizado em áudio.")
    if not _is_strict_int(sample_rate) or sample_rate <= 0:
        raise OrfeuAudioError("sample_rate deve ser um inteiro positivo.")
    if not _is_finite_number(min_duration_s) or float(min_duration_s) <= 0.0:
        raise OrfeuAudioError("min_duration_s deve ser um número finito positivo.")
    if not _is_finite_number(max_duration_s) or float(max_duration_s) <= 0.0:
        raise OrfeuAudioError("max_duration_s deve ser um número finito positivo.")
    if float(min_duration_s) > float(max_duration_s):
        raise OrfeuAudioError("min_duration_s não pode ser maior que max_duration_s.")

    spec = resolve_voice_profile(voice_profile)
    estimated_duration = len(cleaned) / spec.chars_per_second
    duration_s = max(float(min_duration_s), min(float(max_duration_s), estimated_duration))
    total_frames = max(1, int(round(duration_s * sample_rate)))

    # Gera uma sequência determinística de frequências suaves a partir dos caracteres
    chars = [ord(ch) for ch in cleaned[:64]]
    num_segments = max(1, min(len(chars), 24))
    segment_freqs: list[float] = []
    for seg_idx in range(num_segments):
        char_code = chars[seg_idx % len(chars)]
        ratio = (char_code % 32) / 31.0
        freq = spec.base_freq_hz + (ratio - 0.5) * spec.pitch_span_hz
        segment_freqs.append(max(110.0, freq))

    fade_frames = min(int(sample_rate * 0.015), max(1, total_frames // 5))
    samples: list[int] = [0] * total_frames
    phase = 0.0
    two_pi = 2.0 * math.pi
    inv_sr = 1.0 / sample_rate
    frames_per_seg = total_frames / num_segments

    for idx in range(total_frames):
        seg_pos = min(num_segments - 1, int(idx / frames_per_seg))
        freq = segment_freqs[seg_pos]
        phase += two_pi * freq * inv_sr

        envelope = 1.0
        if idx < fade_frames:
            envelope = idx / fade_frames
        elif idx >= total_frames - fade_frames:
            envelope = max(0.0, (total_frames - 1 - idx) / fade_frames)

        # Modulação silábica leve mantendo RMS consistente acima do limiar de silêncio
        syllable_mod = 0.75 + 0.25 * math.sin(two_pi * 4.5 * idx * inv_sr)
        wave_sample = (
            0.80 * math.sin(phase) + 0.20 * math.sin(2.0 * phase)
        ) * spec.amplitude * envelope * syllable_mod
        samples[idx] = max(-32768, min(32767, int(round(wave_sample * 32767.0))))

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_writer:
        wav_writer.setnchannels(1)
        wav_writer.setsampwidth(2)
        wav_writer.setframerate(sample_rate)
        wav_writer.writeframes(struct.pack(f"<{total_frames}h", *samples))

    return buffer.getvalue()


class OrfeuAudioAgent:
    """Agente ORFEU: inspeção WAV PCM, escuta/transcrição e síntese TTS com Heimdall + Mercúrio."""

    def __init__(
        self,
        *,
        transcriber: TranscriberFn | None = None,
        synthesizer: SynthesizerFn | None = None,
        sanitizer: HeimdallSanitizer | None = None,
        default_bus: MercurioEventBus | None = None,
        max_audio_bytes: int = DEFAULT_MAX_AUDIO_BYTES,
        max_duration_s: float = DEFAULT_MAX_DURATION_S,
        max_text_length: int = DEFAULT_MAX_TEXT_LENGTH,
        silence_rms_threshold: float = DEFAULT_SILENCE_RMS_THRESHOLD,
        default_sample_rate: int = DEFAULT_SAMPLE_RATE,
    ) -> None:
        if not _is_strict_int(max_audio_bytes) or max_audio_bytes <= MIN_WAV_HEADER_BYTES:
            raise ValueError("max_audio_bytes deve ser um inteiro maior que o cabeçalho WAV (44 bytes).")
        if not _is_finite_number(max_duration_s) or float(max_duration_s) <= 0.0:
            raise ValueError("max_duration_s deve ser um número finito positivo.")
        if not _is_strict_int(max_text_length) or max_text_length <= 0:
            raise ValueError("max_text_length deve ser um inteiro positivo.")
        if not _is_finite_number(silence_rms_threshold) or not (0.0 <= float(silence_rms_threshold) <= 1.0):
            raise ValueError("silence_rms_threshold deve ser um número finito no intervalo [0.0, 1.0].")
        if not _is_strict_int(default_sample_rate) or default_sample_rate <= 0:
            raise ValueError("default_sample_rate deve ser um inteiro positivo.")

        self._transcriber = transcriber
        self._synthesizer = synthesizer
        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.default_bus = default_bus
        self.max_audio_bytes = int(max_audio_bytes)
        self.max_duration_s = float(max_duration_s)
        self.max_text_length = int(max_text_length)
        self.silence_rms_threshold = float(silence_rms_threshold)
        self.default_sample_rate = int(default_sample_rate)

    def inspect_wav(self, audio_bytes: bytes) -> AudioMetadata:
        """Valida cabeçalho WAV PCM com limites de segurança e calcula duração + RMS/silêncio."""
        if not isinstance(audio_bytes, (bytes, bytearray)):
            raise InvalidWavError("audio_bytes deve ser do tipo bytes.")

        raw_bytes = bytes(audio_bytes)
        size_bytes = len(raw_bytes)
        if size_bytes == 0:
            raise InvalidWavError("Buffer de áudio vazio.")
        if size_bytes > self.max_audio_bytes:
            raise AudioSizeLimitError(
                f"Áudio excede limite de segurança ({size_bytes} > {self.max_audio_bytes} bytes)."
            )
        if size_bytes < MIN_WAV_HEADER_BYTES:
            raise InvalidWavError(
                f"Buffer muito curto para cabeçalho WAV válido ({size_bytes} bytes)."
            )
        if raw_bytes[:4] != b"RIFF" or raw_bytes[8:12] != b"WAVE":
            raise InvalidWavError("Assinatura RIFF/WAVE inválida no cabeçalho de áudio.")

        try:
            with wave.open(io.BytesIO(raw_bytes), "rb") as wav_reader:
                channels = wav_reader.getnchannels()
                sample_width = wav_reader.getsampwidth()
                sample_rate = wav_reader.getframerate()
                frame_count = wav_reader.getnframes()
                compression_type = wav_reader.getcomptype()

                if compression_type != "NONE":
                    raise InvalidWavError(
                        f"Compressão WAV '{compression_type}' não suportada; utilize PCM ('NONE')."
                    )
                if not (1 <= channels <= MAX_WAV_CHANNELS):
                    raise InvalidWavError(
                        f"Número de canais inválido ({channels}); suportado 1..{MAX_WAV_CHANNELS}."
                    )
                if sample_width not in {1, 2, 3, 4}:
                    raise InvalidWavError(
                        f"Largura de amostra PCM inválida ({sample_width} bytes)."
                    )
                if sample_rate <= 0:
                    raise InvalidWavError(f"Taxa de amostragem inválida ({sample_rate} Hz).")
                if frame_count < 0:
                    raise InvalidWavError("Contagem de frames negativa no cabeçalho WAV.")

                duration_s = round(frame_count / sample_rate, 6)
                if duration_s > self.max_duration_s:
                    raise AudioSizeLimitError(
                        f"Duração do áudio ({duration_s:.2f}s) excede limite ({self.max_duration_s:.2f}s)."
                    )

                expected_pcm_bytes = frame_count * channels * sample_width
                frame_stride = channels * sample_width
                declared_data_bytes = _find_wav_data_chunk_size(raw_bytes)
                if declared_data_bytes is not None and declared_data_bytes % frame_stride != 0:
                    raise InvalidWavError(
                        f"WAV truncado no meio de um frame PCM: subchunk data ({declared_data_bytes} bytes) "
                        f"não é múltiplo de {frame_stride}."
                    )
                if expected_pcm_bytes > size_bytes:
                    raise InvalidWavError(
                        "WAV corrompido ou truncado: cabeçalho declara mais frames do que o buffer contém."
                    )

                frames = wav_reader.readframes(frame_count)
        except OrfeuAudioError:
            raise
        except (wave.Error, EOFError, struct.error, OSError) as exc:
            raise InvalidWavError(f"Falha ao decodificar WAV PCM: {exc}") from exc

        if len(frames) != expected_pcm_bytes:
            raise InvalidWavError(
                f"Dados PCM truncados: esperados {expected_pcm_bytes} bytes, lidos {len(frames)} bytes."
            )

        rms, peak = compute_pcm_rms_and_peak(frames, sample_width)
        is_silence = frame_count == 0 or rms < self.silence_rms_threshold

        return AudioMetadata(
            duration_s=duration_s,
            sample_rate=sample_rate,
            channels=channels,
            sample_width=sample_width,
            frame_count=frame_count,
            rms=rms,
            peak=peak,
            is_silence=is_silence,
            voice_activity_detected=not is_silence,
            size_bytes=size_bytes,
            compression_type=compression_type,
        )

    def _offline_fallback_transcribe(self, metadata: AudioMetadata, language: str) -> tuple[str, float]:
        """Fallback determinístico offline quando nenhum motor STT externo é injetado."""
        energy_label = "alta" if metadata.rms >= 0.25 else "moderada"
        text = (
            f"[orfeu-offline lang={language} duracao={metadata.duration_s:.2f}s "
            f"canais={metadata.channels} energia={energy_label}]"
        )
        confidence = round(min(0.85, max(0.35, 0.40 + metadata.rms)), 4)
        return text, confidence

    def _validate_event_context(
        self,
        *,
        project_id: str,
        correlation_id: str | None,
    ) -> tuple[str, str | None]:
        clean_project = (project_id or "").strip() if isinstance(project_id, str) else ""
        if not clean_project:
            raise OrfeuAudioError("project_id não pode ser vazio.")
        if self.sanitizer.detect_threats(clean_project, path="project_id"):
            raise OrfeuAudioError("project_id contém padrão bloqueado pelo Heimdall.")
        clean_project, _ = self.sanitizer.sanitize_text(clean_project)

        clean_corr: str | None = None
        if correlation_id is not None:
            if not isinstance(correlation_id, str) or len(correlation_id.strip()) < 8:
                raise OrfeuAudioError("correlation_id deve ser uma string com pelo menos 8 caracteres.")
            clean_corr = correlation_id.strip()
        return clean_project, clean_corr

    def _sanitize_label(
        self,
        raw: Any,
        *,
        field_name: str,
        default: str,
        max_len: int = 64,
    ) -> tuple[str, list[str]]:
        if raw is not None and not isinstance(raw, str):
            raise OrfeuAudioError(f"{field_name} deve ser uma string.")
        cleaned_raw = (raw or default).strip() or default
        sanitized, findings = self.sanitizer.sanitize_text(cleaned_raw)
        sanitized = sanitized.strip()[:max_len] or default
        return sanitized, findings

    async def listen(
        self,
        audio_bytes: bytes,
        *,
        language: str = "pt-BR",
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
        correlation_id: str | None = None,
    ) -> TranscriptionResult:
        """Inspeciona WAV, executa transcrição (ou fallback offline), sanitiza PII e publica evento."""
        clean_project, clean_corr = self._validate_event_context(
            project_id=project_id,
            correlation_id=correlation_id,
        )
        clean_language, lang_findings = self._sanitize_label(
            language,
            field_name="language",
            default="pt-BR",
            max_len=32,
        )
        metadata = await asyncio.to_thread(self.inspect_wav, audio_bytes)

        if metadata.is_silence:
            raw_text = ""
            confidence = 0.0
        elif self._transcriber is not None:
            try:
                outcome = self._transcriber(audio_bytes, metadata, clean_language)
                if inspect.isawaitable(outcome):
                    outcome = await outcome
            except OrfeuAudioError:
                raise
            except Exception as exc:
                raise OrfeuAudioError(f"Falha no transcriber externo: {type(exc).__name__}: {exc}") from exc

            if isinstance(outcome, tuple) and len(outcome) == 2:
                if not isinstance(outcome[0], str):
                    raise OrfeuAudioError("TranscriberFn retornou texto inválido (esperado str).")
                if not _is_finite_number(outcome[1]):
                    raise OrfeuAudioError("TranscriberFn retornou confiança não-numérica ou não-finita.")
                raw_text = outcome[0]
                confidence = max(0.0, min(1.0, float(outcome[1])))
            elif isinstance(outcome, str):
                raw_text = outcome
                confidence = 0.95
            else:
                raise OrfeuAudioError(
                    "TranscriberFn deve retornar `str` ou `tuple[str, float]`."
                )

            if len(raw_text) > self.max_text_length:
                raise OrfeuAudioError(
                    f"Transcrição excede limite de segurança ({len(raw_text)} > {self.max_text_length} caracteres)."
                )
        else:
            raw_text, confidence = self._offline_fallback_transcribe(metadata, clean_language)

        clean_text, text_findings = self.sanitizer.sanitize_text(raw_text)
        pii_findings = list(dict.fromkeys([*lang_findings, *text_findings]))
        sanitized_pii = bool(pii_findings)
        intent = classify_voice_intent(clean_text, is_silence=metadata.is_silence)

        text_threats = self.sanitizer.detect_threats(clean_text, path="text")
        lang_threats = self.sanitizer.detect_threats(clean_language, path="language")
        detected_threats = [*text_threats, *lang_threats]

        result = TranscriptionResult(
            text=clean_text,
            language=clean_language,
            confidence=round(confidence, 4),
            duration_s=metadata.duration_s,
            is_silence=metadata.is_silence,
            sanitized_pii=sanitized_pii,
            pii_findings=pii_findings,
            intent=intent,
            metadata=metadata,
            event_published=False,
            blocked=bool(detected_threats),
            block_reasons=list(detected_threats),
        )

        target_bus = bus if bus is not None else self.default_bus
        if target_bus is not None:
            event_kwargs: dict[str, Any] = {
                "source": "orfeu",
                "topic": "orfeu.audio.transcribed",
                "project_id": clean_project,
                "payload": {
                    "text": result.text,
                    "language": result.language,
                    "confidence": result.confidence,
                    "duration_s": result.duration_s,
                    "is_silence": result.is_silence,
                    "sanitized_pii": result.sanitized_pii,
                    "pii_findings": result.pii_findings,
                    "intent": result.intent,
                    "sample_rate": metadata.sample_rate,
                    "channels": metadata.channels,
                    "rms": metadata.rms,
                },
            }
            if clean_corr is not None:
                event_kwargs["correlation_id"] = clean_corr
            pub = await target_bus.publish(PantheonEvent(**event_kwargs))
            result.event_published = bool(pub.accepted and not pub.blocked)
            if pub.blocked:
                result.blocked = True
                for reason in pub.block_reasons:
                    if reason not in result.block_reasons:
                        result.block_reasons.append(reason)

        return result

    async def speak(
        self,
        text: str,
        *,
        voice_profile: str = "zios_friendly",
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
        correlation_id: str | None = None,
    ) -> SpeechSynthesisResult:
        """Sanitiza texto via Heimdall, sintetiza WAV PCM válido e publica `orfeu.voice.synthesized`."""
        clean_project, clean_corr = self._validate_event_context(
            project_id=project_id,
            correlation_id=correlation_id,
        )
        if not isinstance(text, str):
            raise OrfeuAudioError("text deve ser uma string.")
        stripped = text.strip()
        if not stripped:
            raise OrfeuAudioError("text não pode ser vazio para síntese de voz.")
        if len(stripped) > self.max_text_length:
            raise OrfeuAudioError(
                f"Texto excede o limite de síntese ({len(stripped)} > {self.max_text_length} caracteres)."
            )

        clean_profile, profile_findings = self._sanitize_label(
            voice_profile,
            field_name="voice_profile",
            default="zios_friendly",
            max_len=64,
        )
        clean_text, text_findings = self.sanitizer.sanitize_text(stripped)
        if len(clean_text) > self.max_text_length:
            clean_text = clean_text[: self.max_text_length].rstrip()
        pii_findings = list(dict.fromkeys([*profile_findings, *text_findings]))
        sanitized_pii = bool(pii_findings)

        text_threats = self.sanitizer.detect_threats(clean_text, path="text")
        profile_threats = self.sanitizer.detect_threats(clean_profile, path="voice_profile")
        detected_threats = [*text_threats, *profile_threats]

        if self._synthesizer is not None:
            try:
                synthesized = self._synthesizer(clean_text, clean_profile)
                if inspect.isawaitable(synthesized):
                    synthesized = await synthesized
            except OrfeuAudioError:
                raise
            except Exception as exc:
                raise OrfeuAudioError(
                    f"Falha no synthesizer externo: {type(exc).__name__}: {exc}"
                ) from exc
            if not isinstance(synthesized, (bytes, bytearray)) or len(synthesized) == 0:
                raise OrfeuAudioError("SynthesizerFn deve retornar bytes WAV não-vazios.")
            audio_bytes = bytes(synthesized)
        else:
            # Garante que a síntese offline sempre respeite max_duration_s e max_audio_bytes do agente
            usable_pcm_bytes = max(2, self.max_audio_bytes - MIN_WAV_HEADER_BYTES)
            max_bytes_duration = usable_pcm_bytes / (self.default_sample_rate * 2)
            effective_max_duration = max(
                1.0 / self.default_sample_rate,
                min(12.0, self.max_duration_s, max_bytes_duration),
            )
            effective_min_duration = min(0.25, effective_max_duration)
            audio_bytes = await asyncio.to_thread(
                synthesize_offline_speech_wav,
                clean_text,
                clean_profile,
                sample_rate=self.default_sample_rate,
                min_duration_s=effective_min_duration,
                max_duration_s=effective_max_duration,
            )

        audio_meta = await asyncio.to_thread(self.inspect_wav, audio_bytes)

        result = SpeechSynthesisResult(
            audio_bytes=audio_bytes,
            mime_type="audio/wav",
            duration_s=audio_meta.duration_s,
            voice_profile=clean_profile,
            text_length=len(clean_text),
            sanitized_pii=sanitized_pii,
            pii_findings=pii_findings,
            sample_rate=audio_meta.sample_rate,
            event_published=False,
            blocked=bool(detected_threats),
            block_reasons=list(detected_threats),
        )

        target_bus = bus if bus is not None else self.default_bus
        if target_bus is not None:
            event_kwargs: dict[str, Any] = {
                "source": "orfeu",
                "topic": "orfeu.voice.synthesized",
                "project_id": clean_project,
                "payload": {
                    "voice_profile": result.voice_profile,
                    "mime_type": result.mime_type,
                    "duration_s": result.duration_s,
                    "text_length": result.text_length,
                    "audio_size_bytes": len(result.audio_bytes),
                    "sample_rate": result.sample_rate,
                    "sanitized_pii": result.sanitized_pii,
                    "pii_findings": result.pii_findings,
                    "text_preview": clean_text[:120],
                },
            }
            if clean_corr is not None:
                event_kwargs["correlation_id"] = clean_corr
            pub = await target_bus.publish(PantheonEvent(**event_kwargs))
            result.event_published = bool(pub.accepted and not pub.blocked)
            if pub.blocked:
                result.blocked = True
                for reason in pub.block_reasons:
                    if reason not in result.block_reasons:
                        result.block_reasons.append(reason)

        return result


__all__ = [
    "AudioMetadata",
    "AudioSizeLimitError",
    "InvalidWavError",
    "OrfeuAgentProtocol",
    "OrfeuAudioAgent",
    "OrfeuAudioError",
    "SpeechSynthesisResult",
    "SynthesizerFn",
    "TranscriberFn",
    "TranscriptionOutput",
    "TranscriptionResult",
    "VOICE_PROFILES",
    "VoiceIntent",
    "VoiceProfileSpec",
    "classify_voice_intent",
    "compute_pcm_rms_and_peak",
    "generate_pcm_wav",
    "resolve_voice_profile",
    "synthesize_offline_speech_wav",
]
