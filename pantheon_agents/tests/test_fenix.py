"""Testes determinísticos ATENA para o agente FÊNIX (Disaster Recovery & Renascimento Atômico)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.fenix import (
    FENIX_RECOVERY_COMPLETED_TOPIC,
    FENIX_SNAPSHOT_CREATED_TOPIC,
    FENIX_SOURCE,
    FenixAgentProtocol,
    FenixRecoveryAgent,
    IntegrityReport,
    RecoveryReport,
    SnapshotFileEntry,
    SnapshotIntegrityError,
    SnapshotManifest,
    _compute_manifest_sha256,
    _sha256_file,
)


def _create_wal_sqlite(db_path: Path, rows: list[tuple[int, str]]) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        conn.executemany("INSERT INTO items (id, name) VALUES (?, ?)", rows)
        conn.commit()


def _read_sqlite_rows(db_path: Path) -> list[tuple[int, str]]:
    with closing(sqlite3.connect(str(db_path))) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        return conn.execute("SELECT id, name FROM items ORDER BY id").fetchall()


def test_protocol_conformance_and_strict_models(tmp_path: Path) -> None:
    agent = FenixRecoveryAgent(tmp_path / "vault", allowed_root=tmp_path)
    assert isinstance(agent, FenixAgentProtocol)

    sha = "a" * 64
    with pytest.raises(ValidationError):
        SnapshotFileEntry(relative_path="cfg.json", size_bytes=10, sha256=sha, extra_field=True)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        SnapshotFileEntry(relative_path="../escape.txt", size_bytes=10, sha256=sha)
    with pytest.raises(ValidationError):
        SnapshotFileEntry(relative_path="/etc/passwd", size_bytes=10, sha256=sha)
    with pytest.raises(ValidationError):
        SnapshotFileEntry(relative_path="C:/Windows/win.ini", size_bytes=10, sha256=sha)
    with pytest.raises(ValidationError):
        IntegrityReport(snapshot_id="snap-01", intact=True, checked_files=1, unknown=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        RecoveryReport(
            snapshot_id="snap-01",
            project_id="pantheon-io",
            correlation_id="corr-12345678",
            target_dir=str(tmp_path),
            restored_files=1,
            unexpected=True,  # type: ignore[call-arg]
        )


@pytest.mark.asyncio
async def test_create_and_verify_sqlite_wal_and_configs(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    vault = tmp_path / "vault"
    db_file = workspace / "db" / "mnemos.db"
    cfg_file = workspace / "config" / "settings.json"
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text('{"mode":"aurora-light","version":1}', encoding="utf-8")

    # Mantém conexão WAL aberta com dados commitados para provar backup consistente sem corrupção
    _create_wal_sqlite(db_file, [(1, "fenix"), (2, "zios")])
    open_conn = sqlite3.connect(str(db_file))
    try:
        open_conn.execute("INSERT INTO items (id, name) VALUES (3, 'heimdall')")
        open_conn.commit()

        agent = FenixRecoveryAgent(vault, allowed_root=workspace)
        manifest = await agent.create_snapshot([workspace], label="release-v1", project_id="pantheon-core")
    finally:
        open_conn.close()

    assert manifest.file_count == 2
    assert manifest.total_bytes > 0
    assert manifest.label == "release-v1"
    assert manifest.project_id == "pantheon-core"
    by_rel = {entry.relative_path: entry for entry in manifest.files}
    assert by_rel["db/mnemos.db"].is_sqlite is True
    assert by_rel["config/settings.json"].is_sqlite is False

    # Garante escrita atômica do manifest.json sem sobras .tmp
    snap_dir = vault / manifest.snapshot_id
    assert (snap_dir / "manifest.json").is_file()
    assert not list(snap_dir.glob("*.tmp.*"))

    integrity = agent.verify_snapshot(manifest.snapshot_id)
    assert integrity.intact is True
    assert integrity.checked_files == 2
    assert integrity.corrupted_files == []
    assert integrity.missing_files == []
    assert _read_sqlite_rows(snap_dir / "files" / "db" / "mnemos.db") == [(1, "fenix"), (2, "zios"), (3, "heimdall")]


@pytest.mark.asyncio
async def test_verify_detects_corruption_missing_manifest_tamper_and_aborts_restore(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    vault = tmp_path / "vault"
    db_file = workspace / "state.db"
    cfg_file = workspace / "app.json"
    _create_wal_sqlite(db_file, [(1, "ok")])
    cfg_file.write_text('{"status":"healthy"}', encoding="utf-8")

    agent = FenixRecoveryAgent(vault, allowed_root=workspace)
    manifest = await agent.create_snapshot([db_file, cfg_file], label="baseline")
    snap_dir = vault / manifest.snapshot_id

    # 1) Corrupção de 1 byte em arquivo regular -> aborta restore sem tocar no destino
    stored_cfg = snap_dir / "files" / "app.json"
    original_cfg = stored_cfg.read_bytes()
    stored_cfg.write_bytes(original_cfg + b"X")
    rep_corrupt = agent.verify_snapshot(manifest.snapshot_id)
    assert rep_corrupt.intact is False
    assert "app.json" in rep_corrupt.corrupted_files

    target = workspace / "restore_attempt"
    with pytest.raises(SnapshotIntegrityError, match="abortada"):
        await agent.restore_snapshot(manifest.snapshot_id, target)
    assert not target.exists()

    # 2) Arquivo ausente no vault
    stored_cfg.unlink()
    rep_missing = agent.verify_snapshot(manifest.snapshot_id)
    assert rep_missing.intact is False
    assert "app.json" in rep_missing.missing_files
    stored_cfg.write_bytes(original_cfg)

    # 3) Corrupção de SQLite + recálculo fraudulento de SHA-256 -> PRAGMA integrity_check ainda pega!
    stored_db = snap_dir / "files" / "state.db"
    stored_db.write_bytes(b"NOT_A_VALID_SQLITE_DATABASE_PAYLOAD" * 8)
    manifest_path = snap_dir / "manifest.json"
    raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for item in raw_manifest["files"]:
        if item["relative_path"] == "state.db":
            item["sha256"] = _sha256_file(stored_db)
            item["size_bytes"] = stored_db.stat().st_size
    raw_manifest["total_bytes"] = sum(item["size_bytes"] for item in raw_manifest["files"])
    raw_manifest["manifest_sha256"] = _compute_manifest_sha256(raw_manifest)
    manifest_path.write_text(json.dumps(raw_manifest), encoding="utf-8")

    rep_sql = agent.verify_snapshot(manifest.snapshot_id)
    assert rep_sql.intact is False
    assert "state.db" in rep_sql.corrupted_files

    # 4) Injeção de path traversal dentro do manifest.json
    raw_manifest["files"][0]["relative_path"] = "../../evil.txt"
    raw_manifest["manifest_sha256"] = _compute_manifest_sha256(raw_manifest)
    manifest_path.write_text(json.dumps(raw_manifest), encoding="utf-8")
    rep_tamper = agent.verify_snapshot(manifest.snapshot_id)
    assert rep_tamper.intact is False
    assert rep_tamper.corrupted_files == ["manifest.json"]


@pytest.mark.asyncio
async def test_atomic_disaster_recovery_with_safety_backup(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    vault = tmp_path / "vault"
    db_file = workspace / "core.db"
    cfg_file = workspace / "config.toml"
    _create_wal_sqlite(db_file, [(1, "alpha"), (2, "beta")])
    cfg_file.write_text("theme = 'light'\n", encoding="utf-8")

    agent = FenixRecoveryAgent(vault, allowed_root=workspace)
    snap = await agent.create_snapshot([db_file, cfg_file], label="golden-state")

    # Simula desastre real: banco SQLite corrompido + config sobrescrita + WAL obsoleto
    db_file.write_bytes(b"CORRUPTED_BYTES_AFTER_CRASH")
    Path(f"{db_file}-wal").write_bytes(b"STALE_WAL_GARBAGE")
    cfg_file.write_text("theme = 'broken'\n", encoding="utf-8")

    report = await agent.restore_snapshot(
        snap.snapshot_id,
        workspace,
        create_safety_backup=True,
        project_id="pantheon-io",
    )
    assert report.dry_run is False
    assert report.pre_restore_verified is True
    assert report.post_restore_verified is True
    assert report.restored_files == 2
    assert report.rollback_snapshot_id is not None

    # Verifica renascimento íntegro dos arquivos e remoção de WAL obsoleto
    assert _read_sqlite_rows(db_file) == [(1, "alpha"), (2, "beta")]
    assert cfg_file.read_text(encoding="utf-8") == "theme = 'light'\n"
    assert not Path(f"{db_file}-wal").exists()

    # O snapshot de segurança pré-restore também é íntegro e auditável
    safety_check = agent.verify_snapshot(report.rollback_snapshot_id)
    assert safety_check.intact is True
    assert safety_check.checked_files == 2


@pytest.mark.asyncio
async def test_dry_run_restore_leaves_target_untouched(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    vault = tmp_path / "vault"
    cfg = workspace / "service.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text('{"v":1}', encoding="utf-8")

    agent = FenixRecoveryAgent(vault, allowed_root=workspace)
    snap = await agent.create_snapshot([cfg], label="v1")
    cfg.write_text('{"v":2}', encoding="utf-8")

    report = await agent.restore_snapshot(snap.snapshot_id, workspace, dry_run=True, create_safety_backup=True)
    assert report.dry_run is True
    assert report.pre_restore_verified is True
    assert report.post_restore_verified is False
    assert report.restored_files == 0
    assert report.rollback_snapshot_id is None
    assert cfg.read_text(encoding="utf-8") == '{"v":2}'
    assert len(agent.list_snapshots()) == 1


@pytest.mark.asyncio
async def test_anti_path_traversal_and_symlink_escape_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")
    inside = workspace / "ok.txt"
    inside.write_text("safe", encoding="utf-8")

    agent = FenixRecoveryAgent(tmp_path / "vault", allowed_root=workspace)
    snap = await agent.create_snapshot([inside], label="safe")

    with pytest.raises(ValueError, match="traversal"):
        await agent.create_snapshot(["../secret.txt"])
    with pytest.raises(ValueError, match="fora da raiz"):
        await agent.create_snapshot([outside])
    with pytest.raises(ValueError, match="traversal"):
        await agent.restore_snapshot(snap.snapshot_id, "../escape_dir")
    with pytest.raises(ValueError, match="fora da raiz"):
        await agent.restore_snapshot(snap.snapshot_id, tmp_path / "outside_target")
    with pytest.raises(ValueError, match="snapshot_id"):
        agent.verify_snapshot("../evil-snap")

    # Testa proteção contra symlink escapando de allowed_root (real se OS permitir, ou simulado)
    link_path = workspace / "evil_link.txt"
    try:
        link_path.symlink_to(outside)
        with pytest.raises(ValueError, match="Symlink|fora da raiz"):
            await agent.create_snapshot([link_path])
    except OSError:
        # Fallback determinístico quando Windows sem Developer Mode bloqueia symlink_to
        monkeypatch.setattr("pantheon_agents.fenix.os.path.islink", lambda p: Path(p) == link_path)
        orig_resolve = Path.resolve

        def _fake_resolve(self: Path, strict: bool = False) -> Path:
            if self == link_path:
                return outside
            return orig_resolve(self, strict=strict)

        monkeypatch.setattr(Path, "resolve", _fake_resolve)
        with pytest.raises(ValueError, match="Symlink"):
            await agent.create_snapshot([link_path])


@pytest.mark.asyncio
async def test_heimdall_sanitizes_pii_and_blocks_threats_in_metadata(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    cfg = workspace / "cfg.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text("{}", encoding="utf-8")
    agent = FenixRecoveryAgent(tmp_path / "vault", allowed_root=workspace)

    snap = await agent.create_snapshot(
        [cfg],
        label="backup de ana@corp.com CPF 123.456.789-00",
        project_id="proj-alpha",
    )
    assert "ana@corp.com" not in snap.label
    assert "123.456.789-00" not in snap.label
    assert "[REDACTED_EMAIL]" in snap.label
    assert "[REDACTED_CPF]" in snap.label

    with pytest.raises(ValueError, match="Heimdall"):
        await agent.create_snapshot([cfg], label="snap'; DROP TABLE users; --")
    with pytest.raises(ValueError, match="Heimdall"):
        await agent.create_snapshot([cfg], project_id="../../etc")
    with pytest.raises(ValueError, match="Heimdall"):
        await agent.restore_snapshot(snap.snapshot_id, workspace, correlation_id="corr-../../bad")


@pytest.mark.asyncio
async def test_mercurio_events_listing_and_defensive_copies(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    cfg = workspace / "node.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text('{"ok":true}', encoding="utf-8")

    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("fenix.#", lambda ev: events.append(ev))

    agent = FenixRecoveryAgent(tmp_path / "vault", allowed_root=workspace, max_history=5)
    s1 = await agent.create_snapshot([cfg], label="s1", project_id="proj-a", correlation_id="corr-fenix-0001", bus=bus)
    s2 = await agent.create_snapshot([cfg], label="s2", project_id="proj-b", correlation_id="corr-fenix-0002", bus=bus)

    target = workspace / "reborn"
    rec = await agent.restore_snapshot(
        s1.snapshot_id,
        target,
        project_id="proj-a",
        correlation_id="corr-fenix-0003",
        bus=bus,
    )
    assert rec.event_published is True
    assert rec.post_restore_verified is True

    topics = [ev.topic for ev in events]
    assert topics == [
        FENIX_SNAPSHOT_CREATED_TOPIC,
        FENIX_SNAPSHOT_CREATED_TOPIC,
        FENIX_RECOVERY_COMPLETED_TOPIC,
    ]
    assert all(ev.source == FENIX_SOURCE for ev in events)
    assert events[0].correlation_id == "corr-fenix-0001"
    assert events[2].correlation_id == "corr-fenix-0003"
    assert events[2].payload["snapshot_id"] == s1.snapshot_id

    # Filtragem por project_id e limite
    only_a = agent.list_snapshots(project_id="proj-a", limit=10)
    assert [m.snapshot_id for m in only_a] == [s1.snapshot_id]
    all_snaps = agent.list_snapshots(limit=10)
    assert {m.snapshot_id for m in all_snaps} == {s1.snapshot_id, s2.snapshot_id}

    # Cópias defensivas: mutar objetos retornados não altera o estado interno
    rec.target_dir = "TAMPERED"
    history = agent.recent_recoveries(limit=5)
    assert len(history) == 1
    assert history[0].target_dir == str(target.resolve())
    history[0].project_id = "MUTATED"
    assert agent.recent_recoveries(limit=1)[0].project_id == "proj-a"
