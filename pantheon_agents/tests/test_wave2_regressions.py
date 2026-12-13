"""Regressões de segurança, concorrência e bordas detectadas pela Onda 2 (5 Bug Hunters)."""

from __future__ import annotations

import asyncio
import json
import math
import struct
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.argos import ArgosSensorAgent, SensorThresholds, SensoryReading
from pantheon_agents.atlas import AtlasInfraAgent, ServiceNodeSpec
from pantheon_agents.demeter import (
    DemeterDigestAgent,
    SecurityBlockedError,
    UnsupportedFormatError,
)
from pantheon_agents.hipnos import HipnosSleepAgent
from pantheon_agents.orfeu import (
    InvalidWavError,
    OrfeuAudioAgent,
    OrfeuAudioError,
    generate_pcm_wav,
    synthesize_offline_speech_wav,
)
from pantheon_agents.perseu import ActionStep, PerseuActionAgent
from pantheon_agents.temis import TemisGovernanceAgent
from zios.core.finops import ChronosFinOpsTracker
from zios.core.memory import ZiosMemory
from zios.db.vectors.store import SemanticMemoryStore


# ---------------------------------------------------------------------------
# PERSEU Regressions (Bug Hunters 4 & 5)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_perseu_blocks_header_injection_reserved_headers_ssrf_bypasses_and_conflicts() -> None:
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("perseu.#", lambda ev: events.append(ev))

    agent = PerseuActionAgent(
        allowed_hosts=[
            "api.safe.example.",  # trailing dot normalized
            "::ffff:169.254.169.254",
            "100.100.100.200",
            "localhost",
            "sub.localhost",
        ],
        bus=bus,
    )

    # 1. SSRF bypasses: IPv4-mapped metadata, Alibaba metadata, localhost, encoded traversal
    for bad_url in [
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://100.100.100.200/latest/meta-data/",
        "http://localhost/admin",
        "http://sub.localhost/secret",
        "https://api.safe.example/%2e%2e/etc/passwd",
        "https://api.safe.example/v1/..",
        "https://api.safe.example:99999/v1",
    ]:
        ok, reasons = agent.validate_url(bad_url)
        assert ok is False, f"Deveria bloquear {bad_url}"
        assert reasons

    # 2. Header CRLF injection & reserved headers
    step_bad_hdr = ActionStep(
        step_id="hdr-1",
        name="bad header",
        action_type="http_request",
        target_url_or_handler="https://api.safe.example/v1/run",
        idempotency_key="idem-hdr-1",
        headers={"X-Custom": "ok\r\nX-Injected: evil", "Host": "evil.com"},
    )
    res_hdr = await agent.execute_step(step_bad_hdr)
    assert res_hdr.blocked is True
    assert res_hdr.event_published is True
    assert any("header_injection" in r for r in res_hdr.block_reasons)

    # 3. Authorization header is preserved on the wire (not corrupted to ***)
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("Authorization", ""))
        return httpx.Response(200, json={"ok": True})

    step_auth = ActionStep(
        step_id="auth-1",
        name="auth request",
        action_type="http_request",
        target_url_or_handler="https://api.safe.example/v1/auth",
        idempotency_key="idem-auth-1",
        headers={"Authorization": "Bearer valid-token-123456"},
        payload={"msg": "hello"},
    )
    res_auth = await agent.execute_step(step_auth, transport=httpx.MockTransport(handler))
    assert res_auth.succeeded is True
    assert seen_auth == ["Bearer valid-token-123456"]

    # 4. Idempotency key conflict with different payload -> blocked
    step_conflict = ActionStep(
        step_id="auth-2",
        name="conflict request",
        action_type="http_request",
        target_url_or_handler="https://api.safe.example/v1/auth",
        idempotency_key="idem-auth-1",
        payload={"msg": "different-payload"},
    )
    res_conflict = await agent.execute_step(step_conflict, transport=httpx.MockTransport(handler))
    assert res_conflict.blocked is True
    assert "idempotency_key_conflict" in res_conflict.block_reasons

    # 5. Concurrent same idempotency_key executes handler only once & 2-arg handler gets sanitized step
    calls = 0
    seen_step_payloads: list[dict] = []

    async def slow_local(payload: dict, step: ActionStep) -> dict:
        nonlocal calls
        calls += 1
        seen_step_payloads.append(dict(step.payload))
        await asyncio.sleep(0.03)
        return {"ran": calls}

    agent.register_handler("sync_job", slow_local)
    step_local = ActionStep(
        step_id="loc-1",
        name="local job",
        action_type="local_handler",
        target_url_or_handler="sync_job",
        idempotency_key="idem-concurrent-1",
        payload={"email": "user@example.com", "task": "sync"},
    )
    r1, r2 = await asyncio.gather(
        agent.execute_step(step_local),
        agent.execute_step(step_local),
    )
    assert calls == 1
    assert {r1.deduplicated, r2.deduplicated} == {False, True}
    assert "user@example.com" not in str(seen_step_payloads[0])


# ---------------------------------------------------------------------------
# ATLAS & ARGOS Regressions (Bug Hunters 1, 4 & 5)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_atlas_sandbox_validation_concurrent_self_heal_and_restart_budget_reset() -> None:
    agent = AtlasInfraAgent()

    # Invalid runtime, string command, bool memory_mb, host seccomp path
    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("svc", runtime="runc")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("svc", command="python -c 1")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("svc", memory_mb=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("svc", seccomp_profile="/etc/shadow")

    # Concurrent self_heal serialized by per-service lock & budget resets after recovery
    state = {"healthy": False, "restarts": 0}

    async def slow_restart() -> bool:
        state["restarts"] += 1
        await asyncio.sleep(0.02)
        state["healthy"] = True
        return True

    agent.register_service(
        ServiceNodeSpec(
            name="worker",
            port=8050,
            max_restarts=1,
            cooldown_seconds=0.0,
            health_check_fn=lambda: state["healthy"],
            restart_fn=slow_restart,
        )
    )
    out1, out2 = await asyncio.gather(agent.self_heal("worker"), agent.self_heal("worker"))
    assert state["restarts"] == 1
    assert {out1.action, out2.action} == {"restarted", "noop_healthy"}
    assert agent.get_service_state("worker")["restart_count"] == 0


@pytest.mark.asyncio
async def test_argos_blocks_nosqli_probe_names_nan_and_preserves_state_on_invalid_project() -> None:
    bus = MercurioEventBus()
    agent = ArgosSensorAgent(bus=bus)

    with pytest.raises(ValueError):
        agent.attach_latency_probe("$where", 120.0)
    with pytest.raises(ValueError):
        agent.attach_latency_probe("tas", True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        SensoryReading(cpu_percent=float("nan"))
    with pytest.raises(ValidationError):
        SensorThresholds(cpu_warn=float("inf"))

    # Invalid project_id must fail BEFORE mutating internal history
    with pytest.raises(ValueError):
        await agent.sense(SensoryReading(cpu_percent=95.0), project_id="'; DROP TABLE x; --")
    assert len(agent.recent_readings()) == 0
    assert agent.health_snapshot()["last_status"] == "calm"

    # Null byte path must not crash read_local_environment
    reading = agent.read_local_environment("bad\x00path")
    assert 0.0 <= reading.disk_percent <= 100.0


# ---------------------------------------------------------------------------
# TEMIS & HIPNOS Regressions (Bug Hunters 2, 4 & 5)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_temis_blocks_sqli_revocation_never_promotes_and_close_guards(tmp_path: Path) -> None:
    db_file = tmp_path / "temis_reg.db"
    agent = TemisGovernanceAgent(db_path=db_file)
    agent.set_consent("u1", True)

    # SQLi payload must be rejected before persisting or auto-executing
    with pytest.raises(ValueError):
        await agent.submit_decision(
            "u1",
            "'; DROP TABLE temis_decisions; --",
            "malicious",
            risk_level="low",
        )

    # Strict bool enforcement
    with pytest.raises(TypeError):
        agent.set_consent("u1", "false")  # type: ignore[arg-type]

    # PII in feedback merges into explain_decision pii_findings
    dec = await agent.submit_decision("u1", "Atualizar cache", "Rotina segura", risk_level="low")
    await agent.review_decision(
        dec.decision_id,
        approved=True,
        feedback="Aprovado por ana@pantheon.test",
    )
    explanation = agent.explain_decision(dec.decision_id)
    assert "email" in explanation["policy_evaluation"]["pii_findings"]
    assert "ana@pantheon.test" not in explanation["feedback"]

    # After close(), operations raise RuntimeError
    agent.close()
    with pytest.raises(RuntimeError):
        agent.get_profile("u1")


@pytest.mark.asyncio
async def test_hipnos_strict_multi_tenant_isolation_and_pruning_before_vectorization() -> None:
    memory = ZiosMemory(user_id="tenant-a", db_path=":memory:")
    memory.persist("Pergunta privada A", "Resposta confidencial A", user_id="tenant-a")
    memory.persist("ping", "pong", user_id="tenant-b")
    memory.persist("Arquitetura Pantheon IO", "ZIOS coordena TAS", user_id="tenant-b")
    memory.persist("Arquitetura   Pantheon IO", "ZIOS   coordena TAS", user_id="tenant-b")

    vectors = SemanticMemoryStore(db_path=":memory:")
    finops = ChronosFinOpsTracker(project_budgets_usd={"proj-b": 0.05})
    await finops.record(
        project_id="proj-a",
        model="gemini-2.5-pro",
        tokens_in=50_000,
        tokens_out=20_000,
    )

    agent = HipnosSleepAgent()
    report = await agent.run_sleep_cycle(
        user_id="tenant-b",
        project_id="proj-b",
        memory=memory,
        vector_store=vectors,
        finops=finops,
        approval_stats={"approvals": 9, "rejections": 1},  # UserAutonomyProfile keys supported!
    )

    # tenant-b must NEVER see tenant-a records or proj-a FinOps spend
    assert report.memories_consolidated == 1
    assert report.duplicates_pruned == 2  # ping/pong noise + normalized duplicate
    assert report.autonomy_adjustments["action"] == "increase_autonomy"
    assert any("Sem chamadas LLM registradas" in rec for rec in report.finops_recommendations)
    assert agent.recent_cycles(0) == []

    # Noise "ping/pong" was NOT vectorized into SemanticMemoryStore
    hits = vectors.semantic_search("tenant-b", "ping pong", top_k=5)
    assert all("ping" not in h.content.lower() for h in hits)


# ---------------------------------------------------------------------------
# ORFEU & DEMETER Regressions (Bug Hunter 3, 4 & 5)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_orfeu_nan_guard_voice_profile_pii_truncated_frame_and_restricted_speak() -> None:
    with pytest.raises(ValueError):
        OrfeuAudioAgent(max_duration_s=float("nan"))
    with pytest.raises(OrfeuAudioError):
        synthesize_offline_speech_wav("oi", sample_rate=0)
    with pytest.raises(OrfeuAudioError):
        generate_pcm_wav(duration_s=float("nan"))

    bus = MercurioEventBus()
    # Restricted max_duration_s=1.0 must still synthesize cleanly without self-failing
    restricted = OrfeuAudioAgent(max_duration_s=1.0, default_bus=bus)
    synth = await restricted.speak(
        "A" * 100,
        voice_profile="perfil_123.456.789-00_user@test.com",
    )
    assert synth.duration_s <= 1.0
    assert synth.sanitized_pii is True
    assert "123.456.789-00" not in synth.voice_profile
    assert "user@test.com" not in synth.voice_profile
    assert synth.event_published is True

    # WAV truncated mid-frame (3 bytes for 16-bit mono) -> InvalidWavError
    base_wav = bytearray(generate_pcm_wav(duration_s=0.05, sample_rate=8000))
    data_idx = base_wav.index(b"data")
    bad_wav = bytes(base_wav[: data_idx + 4]) + struct.pack("<I", 3) + b"\x01\x02\x03"
    with pytest.raises(InvalidWavError):
        restricted.inspect_wav(bad_wav)

    # Transcriber returning NaN confidence or SQLi threat is properly caught/flagged
    nan_agent = OrfeuAudioAgent(transcriber=lambda _b, _m, _l: ("ok", float("nan")))
    tone = generate_pcm_wav(duration_s=0.1, sample_rate=8000, amplitude=0.4)
    with pytest.raises(OrfeuAudioError):
        await nan_agent.listen(tone)

    sqli_agent = OrfeuAudioAgent(transcriber=lambda _b, _m, _l: ("'; DROP TABLE users; --", 0.9))
    sqli_res = await sqli_agent.listen(tone, bus=bus)
    assert sqli_res.blocked is True
    assert sqli_res.event_published is False


@pytest.mark.asyncio
async def test_demeter_pii_filename_nested_json_1col_csv_sqli_depth_and_tenant_isolation(
    tmp_path: Path,
) -> None:
    agent = DemeterDigestAgent()
    bus = MercurioEventBus()
    mem = ZiosMemory(user_id="default-tenant", db_path=":memory:")

    # 1. PII in source_name is redacted BEFORE chunk_id & bus publish
    rep = await agent.digest(
        "Documento limpo para auditoria.",
        source_name="....//....//relatorio-123.456.789-00.txt",
        project_id="tenant-alpha",
        memory=mem,
        bus=bus,
    )
    assert rep.pii_redacted is True
    assert rep.event_published is True
    assert "123.456.789-00" not in rep.source_name
    assert ".." not in rep.source_name
    assert all("123-456-789-00" not in c.chunk_id for c in rep.chunks)
    # Multi-tenant isolation in ZiosMemory
    assert len(mem.list_recent(user_id="tenant-alpha")) == 1
    assert len(mem.list_recent(user_id="default-tenant")) == 0

    # 2. Nested JSON arrays, JSONL array lines & 1-column CSV redact sensitive fields
    nested_json = await agent.digest(
        json.dumps([[{"password": "TOP_SECRET_PASSWORD", "api_key": "k-123"}]]),
        source_name="nested.json",
        fmt="json",
    )
    assert nested_json.pii_redacted is True
    assert "TOP_SECRET_PASSWORD" not in nested_json.chunks[0].content

    jsonl_arr = await agent.digest(
        '[{"password": "JSONL_SECRET_PASS"}]\n',
        source_name="arr.jsonl",
        fmt="jsonl",
    )
    assert jsonl_arr.pii_redacted is True
    assert "JSONL_SECRET_PASS" not in jsonl_arr.chunks[0].content

    csv_1col = await agent.digest("password\nsuper-secret-123\n", source_name="p.csv", fmt="csv")
    assert csv_1col.pii_redacted is True
    assert "super-secret-123" not in csv_1col.chunks[0].content

    # 3. SQLi in structured JSON is blocked before persistence
    with pytest.raises(SecurityBlockedError):
        await agent.digest('{"q": "\'; DROP TABLE users; --"}', source_name="bad.json", fmt="json")

    # 4. Deep JSON nesting does not crash with RecursionError
    deep_json = '{"a":' * 100 + "1" + "}" * 100
    with pytest.raises(ValueError):
        await agent.digest(deep_json, source_name="deep.json", fmt="json")

    # 5. Binary file raises UnsupportedFormatError instead of raw UnicodeDecodeError
    binary_file = tmp_path / "img.bin"
    binary_file.write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe\xfd")
    with pytest.raises(UnsupportedFormatError):
        agent.ingest_file(binary_file, tmp_path)
