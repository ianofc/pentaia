"""FÊNIX — Disaster Recovery, Snapshots Versionados & Renascimento Atômico do Pantheon IO.

Arquétipo: Jean Grey / Fênix / Mulher-Gavião.
Fornece snapshots consistentes de bancos SQLite (`sqlite3.Connection.backup()`) e
arquivos com SHA-256, `PRAGMA integrity_check`, restauração atômica via staging +
`os.replace`, confinamento anti path-traversal em `allowed_root`, blindagem
`HeimdallSanitizer` e telemetria no `MercurioEventBus`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import sqlite3
from collections import deque
from collections.abc import Sequence
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, MercurioEventBus, PantheonEvent

FENIX_SOURCE = "fenix"
FENIX_SNAPSHOT_CREATED_TOPIC = "fenix.snapshot.created"
FENIX_RECOVERY_COMPLETED_TOPIC = "fenix.recovery.completed"
DEFAULT_PROJECT_ID = "pantheon-io"
DEFAULT_MAX_HISTORY = 100

_SQLITE_SUFFIXES: frozenset[str] = frozenset({".db", ".sqlite", ".sqlite3"})
_SQLITE_SIDECARS: tuple[str, ...] = ("-wal", "-shm", "-journal")
_SQLITE_HEADER = b"SQLite format 3\x00"
_SNAPSHOT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,79}\Z")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})


class SnapshotIntegrityError(ValueError):
    """Erro levantado quando um snapshot falha na verificação pré ou pós-restauração."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_snapshot_id(snapshot_id: str) -> str:
    if not isinstance(snapshot_id, str) or _CONTROL_CHAR_RE.search(snapshot_id):
        raise ValueError(f"snapshot_id inválido: '{snapshot_id}'.")
    clean = snapshot_id.strip()
    if not _SNAPSHOT_ID_RE.match(clean):
        raise ValueError(f"snapshot_id inválido: '{snapshot_id}'.")
    return clean


def _validate_manifest_relpath(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("relative_path não pode ser vazio.")
    if _CONTROL_CHAR_RE.search(raw) or "\\" in raw or ":" in raw or _WINDOWS_DRIVE_RE.match(raw):
        raise ValueError(f"relative_path contém padrão proibido: '{raw}'.")
    posix = PurePosixPath(raw)
    if posix.is_absolute() or raw.startswith("/") or not posix.parts or any(p in {"", ".", ".."} for p in posix.parts):
        raise ValueError(f"relative_path inválido ou traversal detectado: '{raw}'.")
    for part in posix.parts:
        stem = part.split(".", 1)[0].strip().lower()
        if stem in _WINDOWS_RESERVED_NAMES:
            raise ValueError(f"relative_path contém nome reservado: '{raw}'.")
    return posix.as_posix()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _is_sqlite_file(path: Path) -> bool:
    """Identifica bancos SQLite reais exclusivamente pelo magic header (evita falso positivo em .db)."""
    try:
        with path.open("rb") as fh:
            return fh.read(len(_SQLITE_HEADER)) == _SQLITE_HEADER
    except OSError:
        return False


def _sqlite_integrity_ok(path: Path) -> bool:
    """Executa PRAGMA integrity_check em modo estritamente somente-leitura/imutável."""
    try:
        uri = f"{path.resolve().as_uri()}?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
            return conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    except (sqlite3.Error, OSError, ValueError):
        return False


def _atomic_write_bytes(dst: Path, content: bytes) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / f".{dst.name}.tmp.{uuid4().hex[:8]}"
    try:
        with tmp.open("wb") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, dst)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _atomic_copy_file(src: Path, dst: Path, *, as_sqlite: bool = False) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / f".{dst.name}.tmp.{uuid4().hex[:8]}"
    try:
        if as_sqlite:
            with closing(sqlite3.connect(str(src), timeout=10.0)) as src_conn:
                with closing(sqlite3.connect(str(tmp), timeout=10.0)) as dst_conn:
                    src_conn.backup(dst_conn)
        else:
            shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _compute_manifest_sha256(payload: dict[str, Any]) -> str:
    canonical = {k: v for k, v in payload.items() if k != "manifest_sha256"}
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class SnapshotFileEntry(BaseModel):
    """Metadados criptográficos de um arquivo incluído em um snapshot FÊNIX."""

    model_config = ConfigDict(extra="forbid")

    relative_path: str = Field(..., min_length=1)
    size_bytes: StrictInt = Field(..., ge=0)
    sha256: str = Field(..., min_length=64, max_length=64)
    is_sqlite: bool = False

    @field_validator("relative_path")
    @classmethod
    def _check_relpath(cls, value: str) -> str:
        return _validate_manifest_relpath(value)


class SnapshotManifest(BaseModel):
    """Manifesto versionado e assinado por SHA-256 de um snapshot FÊNIX."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(..., min_length=2, max_length=80)
    label: str = Field(..., min_length=1, max_length=128)
    project_id: str = Field(..., min_length=1, max_length=128)
    created_at: datetime = Field(default_factory=_utc_now)
    file_count: StrictInt = Field(..., ge=0)
    total_bytes: StrictInt = Field(..., ge=0)
    files: list[SnapshotFileEntry] = Field(default_factory=list)
    manifest_sha256: str = Field(..., min_length=64, max_length=64)

    @field_validator("snapshot_id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        return _validate_snapshot_id(value)


class IntegrityReport(BaseModel):
    """Veredicto estruturado da validação de integridade de um snapshot."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(..., min_length=2, max_length=80)
    intact: bool
    checked_files: StrictInt = Field(..., ge=0)
    corrupted_files: list[str] = Field(default_factory=list)
    missing_files: list[str] = Field(default_factory=list)


class RecoveryReport(BaseModel):
    """Relatório auditável de uma operação de renascimento/restauração atômica."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(..., min_length=2, max_length=80)
    project_id: str = Field(..., min_length=1)
    correlation_id: str = Field(..., min_length=8)
    target_dir: str = Field(..., min_length=1)
    restored_files: StrictInt = Field(..., ge=0)
    dry_run: bool = False
    pre_restore_verified: bool = False
    post_restore_verified: bool = False
    rollback_snapshot_id: str | None = None
    event_published: bool = False


@runtime_checkable
class FenixAgentProtocol(Protocol):
    """Interface formal do agente FÊNIX (Disaster Recovery & Renascimento Atômico)."""

    async def create_snapshot(
        self,
        source_paths: Sequence[str | Path],
        *,
        label: str = "auto",
        project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
    ) -> SnapshotManifest: ...

    def verify_snapshot(self, snapshot_id: str) -> IntegrityReport: ...

    async def restore_snapshot(
        self,
        snapshot_id: str,
        target_root: str | Path,
        *,
        dry_run: bool = False,
        create_safety_backup: bool = True,
        project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
    ) -> RecoveryReport: ...

    def list_snapshots(self, *, project_id: str | None = None, limit: int = 20) -> list[SnapshotManifest]: ...

    def recent_recoveries(self, limit: int = 20) -> list[RecoveryReport]: ...


class FenixRecoveryAgent:
    """Agente FÊNIX para snapshots versionados, auditoria SHA-256/SQLite e restore atômico."""

    def __init__(
        self,
        vault_dir: str | Path,
        *,
        allowed_root: str | Path | None = None,
        sanitizer: HeimdallSanitizer | None = None,
        max_history: int = DEFAULT_MAX_HISTORY,
    ) -> None:
        if not _is_strict_int(max_history) or max_history < 1:
            raise ValueError("max_history deve ser um inteiro positivo.")
        self.vault_dir: Path = Path(vault_dir).resolve()
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        self.allowed_root: Path = (
            Path(allowed_root).resolve() if allowed_root is not None else self.vault_dir.parent.resolve()
        )
        self.sanitizer: HeimdallSanitizer = sanitizer or HeimdallSanitizer()
        self._recoveries: deque[RecoveryReport] = deque(maxlen=max_history)

    def _sanitize_field(self, value: str, field_name: str, *, default: str | None = None) -> str:
        if not isinstance(value, str):
            raise ValueError(f"Campo '{field_name}' deve ser string.")
        if _CONTROL_CHAR_RE.search(value):
            raise ValueError(f"Campo '{field_name}' contém caracteres de controle proibidos.")
        raw = value.strip()
        if not raw:
            if default is not None:
                return default
            raise ValueError(f"Campo '{field_name}' deve ser string não vazia.")
        if self.sanitizer.detect_threats(raw, path=field_name):
            raise ValueError(f"Campo '{field_name}' bloqueado pelo Heimdall.")
        cleaned, _ = self.sanitizer.sanitize_text(raw)
        final = cleaned.strip()
        if not final:
            if default is not None:
                return default
            raise ValueError(f"Campo '{field_name}' vazio após sanitização.")
        return final[:128]

    def _sanitize_correlation_id(self, correlation_id: str | None) -> str:
        if correlation_id is None:
            return f"fenix-{uuid4().hex[:12]}"
        if not isinstance(correlation_id, str):
            raise ValueError("correlation_id deve ser string.")
        if _CONTROL_CHAR_RE.search(correlation_id):
            raise ValueError("correlation_id contém caracteres de controle proibidos.")
        raw = correlation_id.strip()
        if len(raw) < 8:
            raise ValueError("correlation_id deve conter ao menos 8 caracteres.")
        cleaned = self._sanitize_field(raw, "correlation_id")
        if len(cleaned) < 8:
            raise ValueError("correlation_id deve conter ao menos 8 caracteres.")
        return cleaned

    def _resolve_confined(
        self,
        raw_path: str | Path,
        root: Path,
        *,
        must_exist: bool = False,
        forbid_symlink: bool = False,
    ) -> Path:
        if isinstance(raw_path, str):
            if not raw_path.strip() or _CONTROL_CHAR_RE.search(raw_path):
                raise ValueError("Caminho não pode ser vazio nem conter caracteres de controle.")
        candidate = Path(raw_path)
        if not str(candidate).strip():
            raise ValueError("Caminho inválido.")
        if ".." in candidate.parts:
            raise ValueError(f"Path traversal rejeitado: '{raw_path}'.")
        if not candidate.is_absolute():
            candidate = root / candidate
        if forbid_symlink and os.path.islink(candidate):
            raise ValueError(f"Symlink não permitido em caminho confinado: '{raw_path}'.")
        if os.path.islink(candidate) and not candidate.resolve(strict=False).is_relative_to(root):
            raise ValueError(f"Symlink escapando da raiz permitida: '{raw_path}'.")
        resolved = candidate.resolve(strict=must_exist)
        if not resolved.is_relative_to(root):
            raise ValueError(f"Caminho fora da raiz permitida: '{raw_path}'.")
        return resolved

    def _collect_sources(self, source_paths: Sequence[str | Path]) -> list[tuple[str, Path]]:
        if isinstance(source_paths, (str, bytes, bytearray)) or not isinstance(source_paths, Sequence) or not source_paths:
            raise ValueError("source_paths deve ser uma sequência não vazia de caminhos.")
        collected: dict[str, Path] = {}
        for raw in source_paths:
            resolved = self._resolve_confined(raw, self.allowed_root, must_exist=True)
            if resolved.is_file():
                if resolved.is_relative_to(self.vault_dir):
                    raise ValueError("Arquivos internos do vault não podem ser incluídos em snapshots.")
                collected[resolved.relative_to(self.allowed_root).as_posix()] = resolved
            elif resolved.is_dir():
                for child in sorted(resolved.rglob("*")):
                    if os.path.islink(child) and not child.resolve(strict=False).is_relative_to(self.allowed_root):
                        raise ValueError(f"Symlink fora de allowed_root: '{child}'.")
                    if child.is_file():
                        child_res = child.resolve(strict=True)
                        if child_res.is_relative_to(self.vault_dir):
                            continue
                        if not child_res.is_relative_to(self.allowed_root):
                            raise ValueError(f"Arquivo fora de allowed_root: '{child}'.")
                        collected[child_res.relative_to(self.allowed_root).as_posix()] = child_res

        sqlite_bases = {rel for rel, path in collected.items() if _is_sqlite_file(path)}
        filtered = [
            (rel, collected[rel])
            for rel in sorted(collected)
            if not any(rel.endswith(s) and rel[: -len(s)] in sqlite_bases for s in _SQLITE_SIDECARS)
        ]
        if not filtered:
            raise ValueError("Nenhum arquivo elegível encontrado em source_paths.")
        return filtered

    def _snapshot_dir(self, snapshot_id: str) -> Path:
        clean_id = _validate_snapshot_id(snapshot_id)
        candidate = self.vault_dir / clean_id
        if os.path.islink(candidate):
            raise ValueError(f"Symlink proibido no diretório do snapshot: '{snapshot_id}'.")
        snap_dir = candidate.resolve()
        if not snap_dir.is_relative_to(self.vault_dir):
            raise ValueError(f"snapshot_id fora do vault: '{snapshot_id}'.")
        return snap_dir

    def _confined_data_root(self, snap_dir: Path) -> Path:
        return self._resolve_confined(snap_dir / "files", snap_dir, forbid_symlink=True)

    def _create_snapshot_sync(
        self,
        source_paths: Sequence[str | Path],
        *,
        label: str,
        project_id: str,
        allow_corrupt_sqlite_raw_fallback: bool = False,
    ) -> SnapshotManifest:
        files_to_copy = self._collect_sources(source_paths)
        created_at = _utc_now()
        snapshot_id = f"snap-{created_at.strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}"
        snap_dir = self._snapshot_dir(snapshot_id)
        data_root = snap_dir / "files"
        data_root.mkdir(parents=True, exist_ok=True)

        try:
            entries: list[SnapshotFileEntry] = []
            total_bytes = 0
            for rel, src_path in files_to_copy:
                rel_clean = _validate_manifest_relpath(rel)
                dst_path = self._resolve_confined(data_root / rel_clean, data_root)
                is_sqlite = _is_sqlite_file(src_path)
                if is_sqlite:
                    try:
                        _atomic_copy_file(src_path, dst_path, as_sqlite=True)
                        if not _sqlite_integrity_ok(dst_path):
                            raise SnapshotIntegrityError(
                                f"Banco SQLite '{rel_clean}' corrompido na verificação pós-backup."
                            )
                    except (sqlite3.DatabaseError, SnapshotIntegrityError):
                        if not allow_corrupt_sqlite_raw_fallback:
                            raise
                        is_sqlite = False
                        _atomic_copy_file(src_path, dst_path, as_sqlite=False)
                else:
                    _atomic_copy_file(src_path, dst_path, as_sqlite=False)
                size = dst_path.stat().st_size
                total_bytes += size
                entries.append(SnapshotFileEntry(relative_path=rel_clean, size_bytes=size, sha256=_sha256_file(dst_path), is_sqlite=is_sqlite))

            draft = SnapshotManifest(
                snapshot_id=snapshot_id, label=label, project_id=project_id, created_at=created_at,
                file_count=len(entries), total_bytes=total_bytes, files=entries, manifest_sha256="0" * 64,
            )
            serialized = draft.model_dump(mode="json")
            manifest_sha = _compute_manifest_sha256(serialized)
            serialized["manifest_sha256"] = manifest_sha
            manifest = draft.model_copy(update={"manifest_sha256": manifest_sha})
            _atomic_write_bytes(snap_dir / "manifest.json", json.dumps(serialized, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8"))
            return manifest
        except Exception:
            shutil.rmtree(snap_dir, ignore_errors=True)
            raise

    async def create_snapshot(
        self,
        source_paths: Sequence[str | Path],
        *,
        label: str = "auto",
        project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
    ) -> SnapshotManifest:
        """Cria um snapshot versionado consistente de bancos SQLite e arquivos com SHA-256."""
        clean_label = self._sanitize_field(label, "label", default="auto")
        clean_project = self._sanitize_field(project_id, "project_id", default=DEFAULT_PROJECT_ID)
        clean_corr = self._sanitize_correlation_id(correlation_id)

        manifest = await asyncio.to_thread(self._create_snapshot_sync, source_paths, label=clean_label, project_id=clean_project)
        if bus is not None:
            await bus.publish(PantheonEvent(
                correlation_id=clean_corr, source=FENIX_SOURCE, topic=FENIX_SNAPSHOT_CREATED_TOPIC,
                priority="normal", project_id=clean_project, metadata={"agent": FENIX_SOURCE},
                payload={
                    "snapshot_id": manifest.snapshot_id, "label": manifest.label,
                    "file_count": manifest.file_count, "total_bytes": manifest.total_bytes,
                    "manifest_sha256": manifest.manifest_sha256, "created_at": manifest.created_at.isoformat(),
                },
            ))
        return manifest.model_copy(deep=True)

    def _load_manifest(self, snapshot_id: str) -> tuple[SnapshotManifest | None, str | None]:
        try:
            snap_dir = self._snapshot_dir(snapshot_id)
            manifest_path = self._resolve_confined(snap_dir / "manifest.json", snap_dir, forbid_symlink=True)
        except ValueError:
            return None, "corrupted"
        if not manifest_path.is_file():
            return None, "missing"
        try:
            raw_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest = SnapshotManifest.model_validate(raw_data)
        except (OSError, json.JSONDecodeError, ValidationError, ValueError):
            return None, "corrupted"
        seen_paths = {e.relative_path for e in manifest.files}
        if (
            manifest.snapshot_id != snapshot_id
            or manifest.manifest_sha256 != _compute_manifest_sha256(raw_data)
            or manifest.file_count != len(manifest.files)
            or len(seen_paths) != len(manifest.files)
            or manifest.total_bytes != sum(e.size_bytes for e in manifest.files)
        ):
            return None, "corrupted"
        return manifest, None

    def verify_snapshot(self, snapshot_id: str) -> IntegrityReport:
        """Valida `manifest.json`, existência de arquivos, extras inesperados, SHA-256 e SQLite."""
        clean_id = _validate_snapshot_id(snapshot_id)
        manifest, err = self._load_manifest(clean_id)
        if err == "missing":
            return IntegrityReport(snapshot_id=clean_id, intact=False, checked_files=0, missing_files=["manifest.json"])
        if err == "corrupted" or manifest is None:
            return IntegrityReport(snapshot_id=clean_id, intact=False, checked_files=0, corrupted_files=["manifest.json"])

        try:
            snap_dir = self._snapshot_dir(clean_id)
            data_root = self._confined_data_root(snap_dir)
        except ValueError:
            return IntegrityReport(snapshot_id=clean_id, intact=False, checked_files=0, corrupted_files=["files"])

        corrupted: list[str] = []
        missing: list[str] = []
        expected_relpaths: set[str] = set()
        for entry in manifest.files:
            expected_relpaths.add(entry.relative_path)
            try:
                stored = self._resolve_confined(data_root / entry.relative_path, data_root, forbid_symlink=True)
            except ValueError:
                corrupted.append(entry.relative_path)
                continue
            if not stored.is_file():
                missing.append(entry.relative_path)
            elif stored.stat().st_size != entry.size_bytes or _sha256_file(stored) != entry.sha256:
                corrupted.append(entry.relative_path)
            elif entry.is_sqlite and not _sqlite_integrity_ok(stored):
                corrupted.append(entry.relative_path)

        if data_root.is_dir():
            for child in sorted(data_root.rglob("*")):
                if os.path.islink(child) or child.is_file():
                    try:
                        rel_extra = child.relative_to(data_root).as_posix()
                    except ValueError:
                        corrupted.append("files/unexpected")
                        continue
                    if rel_extra not in expected_relpaths:
                        corrupted.append(f"unexpected:{rel_extra}")

        return IntegrityReport(
            snapshot_id=clean_id, intact=(not corrupted and not missing),
            checked_files=len(manifest.files), corrupted_files=corrupted, missing_files=missing,
        )

    def _restore_atomic_sync(self, manifest: SnapshotManifest, target_root: Path) -> tuple[int, bool]:
        if target_root.is_relative_to(self.vault_dir):
            raise ValueError("Restauração sobre o diretório interno do vault não é permitida.")
        snap_dir = self._snapshot_dir(manifest.snapshot_id)
        data_root = self._confined_data_root(snap_dir)
        target_root.mkdir(parents=True, exist_ok=True)
        staging = target_root / f".fenix-staging-{uuid4().hex[:8]}"
        rollback_dir = target_root / f".fenix-rollback-{uuid4().hex[:8]}"
        staging.mkdir(parents=True, exist_ok=True)
        rollback_dir.mkdir(parents=True, exist_ok=True)

        staged: list[tuple[SnapshotFileEntry, Path, Path]] = []
        applied: list[tuple[Path, Path | None]] = []
        try:
            for entry in manifest.files:
                rel = _validate_manifest_relpath(entry.relative_path)
                src = self._resolve_confined(data_root / rel, data_root, must_exist=True, forbid_symlink=True)
                dst = self._resolve_confined(target_root / rel, target_root)
                if not dst.is_relative_to(self.allowed_root) or dst.is_relative_to(self.vault_dir):
                    raise ValueError(f"Destino fora da raiz permitida ou sobre o vault: '{rel}'.")
                stg = staging / rel
                _atomic_copy_file(src, stg, as_sqlite=False)
                if _sha256_file(stg) != entry.sha256 or (entry.is_sqlite and not _sqlite_integrity_ok(stg)):
                    raise SnapshotIntegrityError(f"Falha de integridade no staging para '{rel}'.")
                staged.append((entry, stg, dst))

            for entry, stg, dst in staged:
                dst.parent.mkdir(parents=True, exist_ok=True)
                backup_copy: Path | None = None
                if dst.is_file():
                    backup_copy = rollback_dir / entry.relative_path
                    backup_copy.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, backup_copy)
                os.replace(stg, dst)
                applied.append((dst, backup_copy))
                if entry.is_sqlite:
                    for sfx in _SQLITE_SIDECARS:
                        Path(f"{dst}{sfx}").unlink(missing_ok=True)
        except Exception:
            for dst, backup_copy in reversed(applied):
                try:
                    if backup_copy is not None and backup_copy.is_file():
                        os.replace(backup_copy, dst)
                    else:
                        dst.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            shutil.rmtree(rollback_dir, ignore_errors=True)

        post_ok = all(
            dst.is_file() and _sha256_file(dst) == entry.sha256 and (not entry.is_sqlite or _sqlite_integrity_ok(dst))
            for entry, _, dst in staged
        )
        return len(staged), post_ok

    async def restore_snapshot(
        self,
        snapshot_id: str,
        target_root: str | Path,
        *,
        dry_run: bool = False,
        create_safety_backup: bool = True,
        project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
    ) -> RecoveryReport:
        """Restaura um snapshot atomicamente após pré-verificação e backup de segurança opcional."""
        if not isinstance(dry_run, bool):
            raise TypeError("dry_run deve ser um booleano.")
        if not isinstance(create_safety_backup, bool):
            raise TypeError("create_safety_backup deve ser um booleano.")
        clean_id = _validate_snapshot_id(snapshot_id)
        clean_project = self._sanitize_field(project_id, "project_id", default=DEFAULT_PROJECT_ID)
        clean_corr = self._sanitize_correlation_id(correlation_id)
        resolved_target = self._resolve_confined(target_root, self.allowed_root)
        if resolved_target.is_relative_to(self.vault_dir):
            raise ValueError("Restauração sobre o diretório interno do vault não é permitida.")

        integrity = await asyncio.to_thread(self.verify_snapshot, clean_id)
        if not integrity.intact:
            raise SnapshotIntegrityError(
                f"Restauração abortada: snapshot '{clean_id}' corrompido ou incompleto "
                f"(corrompidos={integrity.corrupted_files}, ausentes={integrity.missing_files})."
            )
        manifest, err = await asyncio.to_thread(self._load_manifest, clean_id)
        if err is not None or manifest is None:
            raise SnapshotIntegrityError(f"Manifesto inválido para snapshot '{clean_id}'.")

        existing = [
            dest for entry in manifest.files
            if (dest := self._resolve_confined(resolved_target / entry.relative_path, resolved_target)).is_file()
        ]
        rollback_id: str | None = None
        restored_count = 0
        post_ok = False

        if not dry_run:
            if create_safety_backup and existing:
                safety = await asyncio.to_thread(
                    self._create_snapshot_sync,
                    existing,
                    label=self._sanitize_field(f"safety-pre-restore-{clean_id[:24]}", "label", default="safety"),
                    project_id=clean_project,
                    allow_corrupt_sqlite_raw_fallback=True,
                )
                rollback_id = safety.snapshot_id
            restored_count, post_ok = await asyncio.to_thread(self._restore_atomic_sync, manifest, resolved_target)

        published = False
        if bus is not None:
            priority: EventPriority = "normal" if (dry_run or post_ok) else "high"
            safe_target_label = resolved_target.name or "target_root"
            if self.sanitizer.detect_threats(safe_target_label, path="target_dir"):
                safe_target_label = "target_root"
            res = await bus.publish(PantheonEvent(
                correlation_id=clean_corr, source=FENIX_SOURCE, topic=FENIX_RECOVERY_COMPLETED_TOPIC,
                priority=priority, project_id=clean_project, metadata={"agent": FENIX_SOURCE},
                payload={
                    "snapshot_id": clean_id, "target_dir": safe_target_label,
                    "restored_files": restored_count, "dry_run": dry_run,
                    "pre_restore_verified": True, "post_restore_verified": post_ok,
                    "rollback_snapshot_id": rollback_id,
                },
            ))
            published = bool(res.accepted and not res.blocked)

        report = RecoveryReport(
            snapshot_id=clean_id, project_id=clean_project, correlation_id=clean_corr,
            target_dir=str(resolved_target), restored_files=restored_count, dry_run=dry_run,
            pre_restore_verified=True, post_restore_verified=post_ok,
            rollback_snapshot_id=rollback_id, event_published=published,
        )
        self._recoveries.append(report.model_copy(deep=True))
        return report.model_copy(deep=True)

    def list_snapshots(self, *, project_id: str | None = None, limit: int = 20) -> list[SnapshotManifest]:
        """Lista manifestos válidos ordenados do mais recente ao mais antigo (cópias defensivas)."""
        if not _is_strict_int(limit) or limit < 1:
            raise ValueError("limit deve ser um inteiro positivo.")
        manifests: list[SnapshotManifest] = []
        if self.vault_dir.exists():
            for child in self.vault_dir.iterdir():
                if child.is_symlink() or not child.is_dir() or not _SNAPSHOT_ID_RE.match(child.name):
                    continue
                try:
                    manifest, err = self._load_manifest(child.name)
                except (ValueError, OSError):
                    continue
                if err is None and manifest is not None and (project_id is None or manifest.project_id == project_id):
                    manifests.append(manifest)
        manifests.sort(key=lambda m: (m.created_at, m.snapshot_id), reverse=True)
        return [item.model_copy(deep=True) for item in manifests[:limit]]

    def recent_recoveries(self, limit: int = 20) -> list[RecoveryReport]:
        """Retorna cópias defensivas dos relatórios recentes de restauração."""
        if not _is_strict_int(limit) or limit < 1:
            raise ValueError("limit deve ser um inteiro positivo.")
        return [item.model_copy(deep=True) for item in list(self._recoveries)[-limit:]]
