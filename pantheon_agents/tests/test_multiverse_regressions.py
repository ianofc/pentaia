"""Regression tests covering all CRITICAL & WARNING findings from Multiverse Bug Hunters (M1-M4)."""

from __future__ import annotations

import json
import sqlite3
import struct
import time
import zlib
from pathlib import Path
from typing import Any

import pytest

from mercurio.bus import MercurioEventBus
from pantheon_agents.apolo import ApoloVisionAgent
from pantheon_agents.delfos import DelfosOracleAgent, DelfosSecurityError
from pantheon_agents.fenix import FenixRecoveryAgent, SnapshotIntegrityError
from pantheon_agents.proteu import (
    ContractAdapterSpec,
    ProteuAdapterAgent,
    SchemaMappingRule,
)


def _minimal_png() -> bytes:
    ihdr = struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
    ihdr_chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF)
    iend_chunk = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + ihdr_chunk + iend_chunk


# ---------------------------------------------------------------------------
# M1: APOLO Regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_apolo_svg_xss_bypasses_redos_overflow_and_short_correlation() -> None:
    agent = ApoloVisionAgent()
    bus = MercurioEventBus(enforce_heimdall=True)

    # 1) Entity tab in javascript:, data: URI, SMIL <set>, <?xml-stylesheet?>
    for svg in (
        b'<svg xmlns="http://www.w3.org/2000/svg"><a href="java&#x09;script:alert(1)"><text>x</text></a></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><use href="data:image/svg+xml;base64,PHN2Zy8+#x"/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><rect><set attributeName="onload" to="alert(1)"/></rect></svg>',
        b'<?xml version="1.0"?><?xml-stylesheet type="text/xsl" href="https://evil.example/x.xsl"?><svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>',
    ):
        rep = await agent.inspect_bytes(svg, filename="evil.svg")
        assert rep.safe is False

    # 2) Benign text "online=yes" in SVG <text> must NOT false-positive
    benign = await agent.inspect_bytes(
        b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50"><text>online=yes</text></svg>',
        filename="ok.svg",
    )
    assert benign.safe is True

    # 3) No quadratic ReDoS on repeated <!DOCTYPE
    t0 = time.perf_counter()
    redos_rep = await agent.inspect_bytes(b"<svg>" + b"<!DOCTYPE " * 4000 + b"</svg>", filename="redos.svg")
    assert redos_rep.safe is False
    assert (time.perf_counter() - t0) < 1.0

    # 4) Huge numeric SVG width must NOT raise OverflowError
    huge = await agent.inspect_bytes(('<svg width="1' + "0" * 400 + '" height="10"></svg>').encode())
    assert huge.safe is False
    assert "excessive_resolution" in huge.security_flags

    # 5) Short 1-char correlation_id and polyglot PNG+SVG
    png = _minimal_png()
    rep_short = await agent.inspect_bytes(png, filename="ok.png", correlation_id="a", bus=bus)
    assert rep_short.event_published is True
    assert len(bus.dead_letters()) == 0

    poly = await agent.inspect_bytes(png + b"<svg><script>alert(1)</script></svg>", filename="poly.png")
    assert poly.safe is False
    assert "polyglot_payload_detected" in poly.security_flags

    # 6) Filename PII redacted and control-char-only project_id rejected
    pii_rep = await agent.inspect_bytes(png, filename="ana@corp.com.png")
    assert "ana@corp.com" not in pii_rep.metadata["filename"]
    with pytest.raises(ValueError):
        await agent.inspect_bytes(png, project_id="\x00\x01")


# ---------------------------------------------------------------------------
# M2: PROTEU Regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_proteu_blocks_bytes_set_bypass_newline_path_and_key_threats() -> None:
    agent = ProteuAdapterAgent()
    bus = MercurioEventBus(enforce_heimdall=True)

    # 1) Newline bypass in dot-path ("constructor\n.x") must be rejected
    with pytest.raises(ValueError):
        SchemaMappingRule(source_path="constructor\n.x", target_path="payload.x")

    # 2) Prefix collision between static_fields and rules must be rejected
    with pytest.raises(ValueError):
        ContractAdapterSpec(
            name="collide_spec",
            source_format="src_a",
            target_format="dst_a",
            static_fields={"payload.a": "scalar"},
            rules=[SchemaMappingRule(source_path="x", target_path="payload.a.b")],
        )

    # 3) Register custom pass-through adapter to verify bytes/set Heimdall inspection
    agent.register_adapter(
        ContractAdapterSpec(
            name="raw_pass",
            source_format="raw_in",
            target_format="pantheon_event",
            rules=[
                SchemaMappingRule(source_path="bin", target_path="payload.bin"),
                SchemaMappingRule(source_path="tags", target_path="payload.tags"),
            ],
        )
    )
    rep = await agent.adapt(
        {
            "bin": b"hello'; DROP TABLE users; --",
            "tags": {"../../etc/passwd", "ana@empresa.com"},
        },
        source_format="raw_in",
        bus=bus,
    )
    assert rep.blocked is True
    assert rep.event_published is True
    assert len(bus.dead_letters()) == 0

    # 4) Malicious project_id rejected; PII correlation_id regenerated cleanly
    with pytest.raises(ValueError):
        await agent.adapt({"campaign_id": "c1"}, source_format="rpg_turn_action", project_id="proj\r\n../../etc/passwd")

    clean_rep = await agent.adapt(
        {"campaign_id": "c1", "student": {"email": "  ana@corp.com  "}},
        source_format="rpg_turn_action",
        correlation_id="corr-ana@corp.com\r\nX:1",
        bus=bus,
    )
    assert "ana@corp.com" not in clean_rep.correlation_id
    assert clean_rep.event_published is True
    assert len(bus.dead_letters()) == 0

    # 5) Malicious dict key with SQLi blocked cleanly without dead-lettering
    key_rep = await agent.adapt(
        {"'; DROP TABLE users; --": "val"},
        source_format="rpg_turn_action",
        bus=bus,
    )
    assert key_rep.blocked is True
    assert key_rep.event_published is True
    assert len(bus.dead_letters()) == 0


# ---------------------------------------------------------------------------
# M3: DELFOS Regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delfos_null_byte_bypass_source_ref_pii_and_bus_neutralization(tmp_path: Path) -> None:
    agent = DelfosOracleAgent()
    bus = MercurioEventBus(enforce_heimdall=True)

    # 1) Null-byte injection in query must still raise DelfosSecurityError
    with pytest.raises(DelfosSecurityError):
        await agent.ask("DR\x00OP TABLE users", project_id="proj-a")
    with pytest.raises(DelfosSecurityError):
        await agent.ask("'\x00 OR '1'='1", project_id="proj-a")
    with pytest.raises(ValueError):
        await agent.ask("\x00\x01\x02", project_id="proj-a")

    # 2) SQLi/PII project_id rejected
    with pytest.raises(ValueError):
        await agent.ask("arquitetura", project_id="proj'; DROP TABLE users; --")

    # 3) Filename containing PII is redacted in citation.source_ref AND security ADR with SQLi examples publishes cleanly
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "cliente_maria@corp.com.md").write_text(
        "Politica de seguranca: exemplos bloqueados ' OR '1'='1 e UNION ALL SELECT e '; -- no login.",
        encoding="utf-8",
    )
    agent.register_markdown_root(docs, project_id="proj-a")

    # 4) Failing custom source and None-project_id custom item must NOT crash or leak
    def broken_source(query: str, project_id: str) -> list[dict[str, Any]]:
        raise RuntimeError("boom")

    def leaky_source(query: str, project_id: str) -> list[dict[str, Any]]:
        return [{"snippet": "segredo de outro tenant", "score": 0.99, "metadata": {"project_id": None}}]

    agent.register_knowledge_source("broken", broken_source)
    agent.register_knowledge_source("leaky", leaky_source)

    rep = await agent.ask("Politica de seguranca no login", project_id="proj-a", bus=bus)
    assert rep.event_published is True
    assert len(bus.dead_letters()) == 0
    assert len(rep.citations) == 1
    assert "maria@corp.com" not in rep.citations[0].source_ref
    assert rep.pii_redacted is True


# ---------------------------------------------------------------------------
# M4: FENIX Regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fenix_vault_protection_extra_files_non_sqlite_db_and_rollback(tmp_path: Path) -> None:
    root = tmp_path / "env"
    root.mkdir()
    vault = root / "vault"
    data = root / "data"
    data.mkdir()
    (data / "thumbs.db").write_bytes(b"NOT A REAL SQLITE DATABASE")
    (data / "app.json").write_text('{"v":1}', encoding="utf-8")

    # 1) Non-SQLite .db file succeeds via magic-header detection (not blindly calling sqlite3.backup)
    agent = FenixRecoveryAgent(vault)  # allowed_root defaults to root
    snap = await agent.create_snapshot([data / "thumbs.db", data / "app.json"], label="v1")
    assert all(f.is_sqlite is False for f in snap.files)
    assert agent.verify_snapshot(snap.snapshot_id).intact is True

    # 2) Restoring onto vault_dir or snapshotting vault internal file must be rejected
    with pytest.raises(ValueError):
        await agent.restore_snapshot(snap.snapshot_id, vault, create_safety_backup=False)
    with pytest.raises(ValueError):
        await agent.create_snapshot([vault / snap.snapshot_id / "manifest.json"])

    # 3) Extra unexpected file injected into vault/<snap>/files/ must fail verify_snapshot
    extra = vault / snap.snapshot_id / "files" / "backdoor.py"
    extra.write_text("evil", encoding="utf-8")
    check = agent.verify_snapshot(snap.snapshot_id)
    assert check.intact is False
    assert any("backdoor.py" in c for c in check.corrupted_files)
    extra.unlink()
    assert agent.verify_snapshot(snap.snapshot_id).intact is True

    # 4) Page-2 corrupted SQLite fails create_snapshot AND cleans up orphan snap dir
    bad_db = data / "corrupt.db"
    conn = sqlite3.connect(str(bad_db))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, body TEXT)")
    conn.executemany("INSERT INTO t (body) VALUES (?)", [("x" * 200,) for _ in range(80)])
    conn.commit()
    conn.close()
    raw = bytearray(bad_db.read_bytes())
    raw[4096:4200] = b"\xff" * 104
    bad_db.write_bytes(bytes(raw))

    before_dirs = {p.name for p in vault.iterdir() if p.is_dir()}
    with pytest.raises(SnapshotIntegrityError):
        await agent.create_snapshot([bad_db], label="bad-db")
    after_dirs = {p.name for p in vault.iterdir() if p.is_dir()}
    assert after_dirs == before_dirs  # zero orphan directories left in vault!

    # 5) Control chars in label and non-bool dry_run rejected
    with pytest.raises(ValueError):
        await agent.create_snapshot([data / "app.json"], label="release\r\n")
    with pytest.raises(TypeError):
        await agent.restore_snapshot(snap.snapshot_id, root / "out", dry_run="false")  # type: ignore[arg-type]
