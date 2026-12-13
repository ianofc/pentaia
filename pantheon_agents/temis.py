"""TÊMIS: Bússola Moral, Consciência Ética & Autonomia Progressiva Human-in-the-Loop.

Orquestra a governança ética das decisões propostas pelo ZIOS ao longo de sua
evolução — desde o modo companheiro/tutorial estilo Age of Empires 1 e 2 até a
autonomia confiável sob supervisão transparente, consentimento LGPD explícito,
calibração contínua de confiança e trilha auditável em SQLite.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, MercurioEventBus, PantheonEvent

logger = logging.getLogger(__name__)

AutonomyStage = Literal[
    "tutorial",
    "observer",
    "autonomous_with_confirmation",
    "autonomous_trusted",
]
RiskLevel = Literal["low", "medium", "high"]
DecisionStatus = Literal["pending", "approved", "rejected", "auto_executed"]
AarEventType = Literal[
    "proposta_gerada",
    "confirmada_sem_edicao",
    "editada_pelo_usuario",
    "rejeitada",
]
PatternAutonomyMode = Literal["require_confirmation", "autonomous_silent"]

_VALID_AAR_EVENTS: frozenset[str] = frozenset({
    "proposta_gerada",
    "confirmada_sem_edicao",
    "editada_pelo_usuario",
    "rejeitada",
})
AAR_PROMOTION_MIN_OCCURRENCES = 10
AAR_PROMOTION_MIN_RATE = 0.90

AUTONOMY_STAGES: tuple[AutonomyStage, ...] = (
    "tutorial",
    "observer",
    "autonomous_with_confirmation",
    "autonomous_trusted",
)
_VALID_RISK_LEVELS: frozenset[str] = frozenset({"low", "medium", "high"})

_INITIAL_TRUST_SCORE: float = 0.20
_APPROVAL_DELTAS: dict[RiskLevel, float] = {
    "low": 0.08,
    "medium": 0.10,
    "high": 0.12,
}
_REJECTION_PENALTIES: dict[RiskLevel, float] = {
    "low": 0.12,
    "medium": 0.15,
    "high": 0.20,
}
_CONSECUTIVE_REJECTION_EXTRA_PENALTY: float = 0.08

_RISK_TO_EVENT_PRIORITY: dict[RiskLevel, EventPriority] = {
    "low": "low",
    "medium": "normal",
    "high": "high",
}

_STAGE_DESCRIPTIONS: dict[AutonomyStage, str] = {
    "tutorial": (
        "Modo tutorial guiado: ZIOS explica cada passo com clareza e sempre "
        "aguarda confirmação humana antes de agir."
    ),
    "observer": (
        "Modo observador: ZIOS aprende seus padrões e sugere ações com "
        "justificativa transparente, mantendo confirmação humana obrigatória."
    ),
    "autonomous_with_confirmation": (
        "Autonomia com confirmação: ZIOS prepara planos completos de forma "
        "proativa, mas solicita aprovação explícita antes de executar."
    ),
    "autonomous_trusted": (
        "Autonomia confiável: com consentimento LGPD ativo, ZIOS pode executar "
        "automaticamente ações de risco baixo com trilha auditável completa; "
        "riscos médios e altos continuam exigindo confirmação humana."
    ),
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _clamp_trust(value: float) -> float:
    numeric = float(value)
    if not math.isfinite(numeric):
        return 0.0
    return round(max(0.0, min(1.0, numeric)), 4)


def _normalize_required_text(value: str, field_name: str) -> str:
    clean = value.strip() if isinstance(value, str) else ""
    if not clean:
        raise ValueError(f"O campo '{field_name}' não pode ser vazio.")
    return clean


def _parse_iso_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


class UserAutonomyProfile(BaseModel):
    """Perfil persistente de autonomia progressiva e consentimento LGPD do usuário."""

    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(..., min_length=1)
    stage: AutonomyStage = "tutorial"
    trust_score: float = Field(default=_INITIAL_TRUST_SCORE, ge=0.0, le=1.0)
    approvals: int = Field(default=0, ge=0)
    rejections: int = Field(default=0, ge=0)
    consent_lgpd: bool = False
    consecutive_approvals: int = Field(default=0, ge=0)
    consecutive_rejections: int = Field(default=0, ge=0)
    updated_at: datetime = Field(default_factory=_utc_now)


class PendingDecision(BaseModel):
    """Registro auditável de uma decisão proposta ou auto-executada sob governança TÊMIS."""

    model_config = ConfigDict(extra="forbid")

    decision_id: str = Field(default_factory=lambda: f"dec-{uuid4().hex[:12]}")
    user_id: str = Field(..., min_length=1)
    project_id: str = Field(default="pantheon-io", min_length=1)
    action: str = Field(..., min_length=1)
    rationale: str = Field(..., min_length=1)
    risk_level: RiskLevel = "medium"
    status: DecisionStatus = "pending"
    created_at: datetime = Field(default_factory=_utc_now)
    decided_at: datetime | None = None
    feedback: str = ""
    event_published: bool = False


@runtime_checkable
class TemisAgentProtocol(Protocol):
    """Interface formal do agente TÊMIS (governança ética e autonomia progressiva)."""

    def get_profile(self, user_id: str) -> UserAutonomyProfile: ...

    def set_consent(self, user_id: str, granted: bool) -> UserAutonomyProfile: ...

    async def submit_decision(
        self,
        user_id: str,
        action: str,
        rationale: str,
        *,
        risk_level: RiskLevel = "medium",
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
    ) -> PendingDecision: ...

    async def review_decision(
        self,
        decision_id: str,
        *,
        approved: bool,
        feedback: str = "",
        bus: MercurioEventBus | None = None,
    ) -> PendingDecision: ...

    def list_pending(self, user_id: str | None = None) -> list[PendingDecision]: ...

    def explain_decision(self, decision_id: str) -> dict[str, Any]: ...


class TemisGovernanceAgent:
    """Agente TÊMIS com persistência SQLite, guarda LGPD, sanitização Heimdall e Pub/Sub Mercúrio."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        *,
        sanitizer: HeimdallSanitizer | None = None,
        default_bus: MercurioEventBus | None = None,
    ) -> None:
        raw_path = str(db_path).strip() if db_path is not None else ":memory:"
        if not raw_path:
            raw_path = ":memory:"

        self._sanitizer = sanitizer or HeimdallSanitizer()
        self._default_bus = default_bus
        self._closed = False
        self._is_in_memory = raw_path == ":memory:"
        if self._is_in_memory:
            self.db_path = ":memory:"
            self._shared_conn: sqlite3.Connection | None = sqlite3.connect(":memory:")
            self._shared_conn.row_factory = sqlite3.Row
        else:
            path_obj = Path(raw_path).expanduser()
            if path_obj.parent and str(path_obj.parent) not in {"", "."}:
                path_obj.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(path_obj)
            self._shared_conn = None

        self._init_db()

    def __enter__(self) -> TemisGovernanceAgent:
        self._ensure_open()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("TemisGovernanceAgent já foi encerrado (close() foi chamado).")

    def close(self) -> None:
        """Fecha a conexão compartilhada e marca o agente como encerrado."""
        self._closed = True
        if self._shared_conn is not None:
            self._shared_conn.close()
            self._shared_conn = None

    def _connect(self) -> sqlite3.Connection:
        self._ensure_open()
        if self._shared_conn is not None:
            return self._shared_conn
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        schema_sql = """
        CREATE TABLE IF NOT EXISTS temis_user_profiles (
            user_id TEXT PRIMARY KEY,
            stage TEXT NOT NULL,
            trust_score REAL NOT NULL,
            approvals INTEGER NOT NULL DEFAULT 0,
            rejections INTEGER NOT NULL DEFAULT 0,
            consecutive_approvals INTEGER NOT NULL DEFAULT 0,
            consecutive_rejections INTEGER NOT NULL DEFAULT 0,
            consent_lgpd INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS temis_decisions (
            decision_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            action TEXT NOT NULL,
            rationale TEXT NOT NULL,
            risk_level TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            decided_at TEXT,
            feedback TEXT NOT NULL DEFAULT '',
            stage_at_submission TEXT NOT NULL,
            trust_score_at_submission REAL NOT NULL,
            consent_lgpd_at_submission INTEGER NOT NULL,
            policy_rule TEXT NOT NULL,
            correlation_id TEXT NOT NULL,
            pii_findings_json TEXT NOT NULL DEFAULT '[]'
        );

        CREATE INDEX IF NOT EXISTS idx_temis_decisions_status_user
            ON temis_decisions (status, user_id, created_at ASC);

        CREATE TABLE IF NOT EXISTS temis_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            decision_id TEXT,
            user_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            details_json TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_temis_audit_decision
            ON temis_audit_log (decision_id, id ASC);

        CREATE TABLE IF NOT EXISTS temis_aar_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            pattern_key TEXT NOT NULL,
            event_type TEXT NOT NULL,
            project_id TEXT NOT NULL,
            decision_id TEXT,
            mode_at_event TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_temis_aar_user_pattern
            ON temis_aar_events (user_id, pattern_key, id ASC);

        CREATE TABLE IF NOT EXISTS temis_pattern_autonomy (
            user_id TEXT NOT NULL,
            pattern_key TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT 'require_confirmation',
            last_demotion_event_id INTEGER NOT NULL DEFAULT 0,
            demotions INTEGER NOT NULL DEFAULT 0,
            promoted_at TEXT,
            demoted_at TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, pattern_key)
        );
        """
        if self._shared_conn is not None:
            self._shared_conn.executescript(schema_sql)
            self._shared_conn.commit()
            return

        with closing(self._connect()) as conn:
            conn.executescript(schema_sql)
            conn.commit()

    def _row_to_profile(self, row: sqlite3.Row) -> UserAutonomyProfile:
        return UserAutonomyProfile(
            user_id=str(row["user_id"]),
            stage=row["stage"],
            trust_score=_clamp_trust(float(row["trust_score"])),
            approvals=int(row["approvals"]),
            rejections=int(row["rejections"]),
            consent_lgpd=bool(row["consent_lgpd"]),
            consecutive_approvals=int(row["consecutive_approvals"]),
            consecutive_rejections=int(row["consecutive_rejections"]),
            updated_at=_parse_iso_datetime(row["updated_at"]) or _utc_now(),
        )

    def _row_to_decision(self, row: sqlite3.Row) -> PendingDecision:
        return PendingDecision(
            decision_id=str(row["decision_id"]),
            user_id=str(row["user_id"]),
            project_id=str(row["project_id"]),
            action=str(row["action"]),
            rationale=str(row["rationale"]),
            risk_level=row["risk_level"],
            status=row["status"],
            created_at=_parse_iso_datetime(row["created_at"]) or _utc_now(),
            decided_at=_parse_iso_datetime(row["decided_at"]),
            feedback=str(row["feedback"] or ""),
        )

    def _save_profile_in_conn(
        self,
        conn: sqlite3.Connection,
        profile: UserAutonomyProfile,
    ) -> None:
        conn.execute(
            """
            INSERT INTO temis_user_profiles (
                user_id, stage, trust_score, approvals, rejections,
                consecutive_approvals, consecutive_rejections, consent_lgpd, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                stage = excluded.stage,
                trust_score = excluded.trust_score,
                approvals = excluded.approvals,
                rejections = excluded.rejections,
                consecutive_approvals = excluded.consecutive_approvals,
                consecutive_rejections = excluded.consecutive_rejections,
                consent_lgpd = excluded.consent_lgpd,
                updated_at = excluded.updated_at
            """,
            (
                profile.user_id,
                profile.stage,
                _clamp_trust(profile.trust_score),
                profile.approvals,
                profile.rejections,
                profile.consecutive_approvals,
                profile.consecutive_rejections,
                1 if profile.consent_lgpd else 0,
                profile.updated_at.isoformat(),
            ),
        )

    def _append_audit_in_conn(
        self,
        conn: sqlite3.Connection,
        *,
        decision_id: str | None,
        user_id: str,
        event_type: str,
        details: dict[str, Any],
        recorded_at: datetime | None = None,
    ) -> None:
        ts = (recorded_at or _utc_now()).isoformat()
        conn.execute(
            """
            INSERT INTO temis_audit_log (decision_id, user_id, event_type, details_json, recorded_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                decision_id,
                user_id,
                event_type,
                json.dumps(details, ensure_ascii=False, sort_keys=True),
                ts,
            ),
        )

    def _get_or_create_profile_in_conn(
        self,
        conn: sqlite3.Connection,
        user_id: str,
    ) -> UserAutonomyProfile:
        clean_user = _normalize_required_text(user_id, "user_id")
        row = conn.execute(
            "SELECT * FROM temis_user_profiles WHERE user_id = ?",
            (clean_user,),
        ).fetchone()
        if row is not None:
            return self._row_to_profile(row)

        now = _utc_now()
        profile = UserAutonomyProfile(
            user_id=clean_user,
            stage="tutorial",
            trust_score=_INITIAL_TRUST_SCORE,
            approvals=0,
            rejections=0,
            consent_lgpd=False,
            consecutive_approvals=0,
            consecutive_rejections=0,
            updated_at=now,
        )
        self._save_profile_in_conn(conn, profile)
        self._append_audit_in_conn(
            conn,
            decision_id=None,
            user_id=clean_user,
            event_type="profile_initialized",
            details={
                "stage": profile.stage,
                "trust_score": profile.trust_score,
                "consent_lgpd": profile.consent_lgpd,
            },
            recorded_at=now,
        )
        return profile

    @staticmethod
    def _compute_stage(
        *,
        current_stage: AutonomyStage,
        trust_score: float,
        approvals: int,
        consecutive_rejections: int,
        consent_lgpd: bool,
        was_rejected: bool = False,
    ) -> AutonomyStage:
        """Determina o estágio de autonomia com base em confiança, histórico e guarda LGPD."""
        if (
            trust_score >= 0.85
            and approvals >= 7
            and consent_lgpd
            and consecutive_rejections == 0
        ):
            target_stage: AutonomyStage = "autonomous_trusted"
        elif trust_score >= 0.60 and approvals >= 5:
            target_stage = "autonomous_with_confirmation"
        elif trust_score >= 0.35 and approvals >= 2:
            target_stage = "observer"
        else:
            target_stage = "tutorial"

        current_idx = AUTONOMY_STAGES.index(current_stage)
        target_idx = AUTONOMY_STAGES.index(target_stage)

        if was_rejected:
            # Rejeição nunca promove o estágio; rejeições consecutivas forçam queda imediata.
            demoted_idx = min(current_idx, target_idx)
            if consecutive_rejections >= 2 and demoted_idx == current_idx and current_idx > 0:
                demoted_idx = current_idx - 1
            if current_stage == "autonomous_trusted" and demoted_idx == current_idx:
                demoted_idx = current_idx - 1
            return AUTONOMY_STAGES[max(0, demoted_idx)]

        # Sem consentimento LGPD, o teto máximo permitido é `autonomous_with_confirmation`.
        if not consent_lgpd and target_stage == "autonomous_trusted":
            return "autonomous_with_confirmation"

        return AUTONOMY_STAGES[target_idx]

    @staticmethod
    def _evaluate_policy(
        profile: UserAutonomyProfile,
        risk_level: RiskLevel,
    ) -> tuple[DecisionStatus, str]:
        """Avalia se a decisão pode ser auto-executada ou se exige confirmação humana."""
        if not profile.consent_lgpd:
            return "pending", "lgpd_consent_required"
        if risk_level == "high":
            return "pending", "high_risk_requires_human_confirmation"
        if profile.stage in {"tutorial", "observer"}:
            return "pending", f"stage_{profile.stage}_requires_human_confirmation"
        if profile.stage == "autonomous_with_confirmation":
            return "pending", "stage_autonomous_with_confirmation_requires_approval"
        if profile.stage == "autonomous_trusted" and risk_level == "low":
            return "auto_executed", "trusted_low_risk_auto_executed"
        return "pending", "medium_risk_requires_human_confirmation"

    def get_profile(self, user_id: str) -> UserAutonomyProfile:
        """Retorna (ou inicializa em modo tutorial) o perfil de autonomia do usuário."""
        self._ensure_open()
        clean_user = _normalize_required_text(user_id, "user_id")
        if self._shared_conn is not None:
            profile = self._get_or_create_profile_in_conn(self._shared_conn, clean_user)
            self._shared_conn.commit()
            return profile

        with closing(self._connect()) as conn:
            profile = self._get_or_create_profile_in_conn(conn, clean_user)
            conn.commit()
            return profile

    def set_consent(self, user_id: str, granted: bool) -> UserAutonomyProfile:
        """Atualiza explicitamente o consentimento LGPD e recalibra o teto de autonomia."""
        self._ensure_open()
        if not isinstance(granted, bool):
            raise TypeError("O campo 'granted' deve ser estritamente booleano (True ou False).")
        clean_user = _normalize_required_text(user_id, "user_id")
        now = _utc_now()

        def _apply(conn: sqlite3.Connection) -> UserAutonomyProfile:
            current = self._get_or_create_profile_in_conn(conn, clean_user)
            previous_stage = current.stage
            if not granted:
                # Revogar consentimento nunca promove estágio; apenas reduz teto se estava em autonomous_trusted.
                next_stage: AutonomyStage = (
                    "autonomous_with_confirmation"
                    if current.stage == "autonomous_trusted"
                    else current.stage
                )
            elif current.consecutive_rejections > 0:
                # Com rejeições consecutivas pendentes, conceder consentimento não promove estágio.
                next_stage = current.stage
            else:
                next_stage = self._compute_stage(
                    current_stage=current.stage,
                    trust_score=current.trust_score,
                    approvals=current.approvals,
                    consecutive_rejections=current.consecutive_rejections,
                    consent_lgpd=True,
                    was_rejected=False,
                )
            updated = current.model_copy(
                update={
                    "consent_lgpd": granted,
                    "stage": next_stage,
                    "updated_at": now,
                }
            )
            self._save_profile_in_conn(conn, updated)
            self._append_audit_in_conn(
                conn,
                decision_id=None,
                user_id=clean_user,
                event_type="consent_updated",
                details={
                    "previous_consent_lgpd": current.consent_lgpd,
                    "consent_lgpd": granted,
                    "previous_stage": previous_stage,
                    "stage": next_stage,
                },
                recorded_at=now,
            )
            return updated

        if self._shared_conn is not None:
            profile = _apply(self._shared_conn)
            self._shared_conn.commit()
            return profile

        with closing(self._connect()) as conn:
            profile = _apply(conn)
            conn.commit()
            return profile

    async def submit_decision(
        self,
        user_id: str,
        action: str,
        rationale: str,
        *,
        risk_level: RiskLevel = "medium",
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
    ) -> PendingDecision:
        """Submete uma decisão do ZIOS à avaliação ética/LGPD da TÊMIS e notifica o barramento."""
        self._ensure_open()
        clean_user = _normalize_required_text(user_id, "user_id")
        clean_action_raw = _normalize_required_text(action, "action")
        clean_rationale_raw = _normalize_required_text(rationale, "rationale")
        clean_project_raw = _normalize_required_text(project_id, "project_id")
        if risk_level not in _VALID_RISK_LEVELS:
            raise ValueError(
                f"Nível de risco inválido '{risk_level}'. Use 'low', 'medium' ou 'high'."
            )

        # Inspeção Zero-Trust de ameaças (SQLi/NoSQLi/path traversal) antes de persistir ou auto-executar
        threats: list[str] = []
        threats.extend(self._sanitizer.detect_threats(clean_user, path="user_id"))
        threats.extend(self._sanitizer.detect_threats(clean_action_raw, path="action"))
        threats.extend(self._sanitizer.detect_threats(clean_rationale_raw, path="rationale"))
        threats.extend(self._sanitizer.detect_threats(clean_project_raw, path="project_id"))
        if threats:
            raise ValueError(
                f"Decisão bloqueada pelo Heimdall por ameaça de segurança: {', '.join(threats)}."
            )

        sanitized_project, project_findings = self._sanitizer.sanitize_text(clean_project_raw)
        clean_project = sanitized_project.strip() or "pantheon-io"
        sanitized_action, action_findings = self._sanitizer.sanitize_text(clean_action_raw)
        sanitized_rationale, rationale_findings = self._sanitizer.sanitize_text(clean_rationale_raw)
        combined_findings = sorted(set(action_findings + rationale_findings + project_findings))

        now = _utc_now()
        decision_id = f"dec-{uuid4().hex[:12]}"
        correlation_id = str(uuid4())

        def _persist(conn: sqlite3.Connection) -> tuple[PendingDecision, UserAutonomyProfile, str]:
            profile = self._get_or_create_profile_in_conn(conn, clean_user)
            status, policy_rule = self._evaluate_policy(profile, risk_level)
            decided_at = now if status == "auto_executed" else None

            decision = PendingDecision(
                decision_id=decision_id,
                user_id=clean_user,
                project_id=clean_project,
                action=sanitized_action,
                rationale=sanitized_rationale,
                risk_level=risk_level,
                status=status,
                created_at=now,
                decided_at=decided_at,
                feedback=(
                    "Auto-executada sob governança TÊMIS (estágio autonomous_trusted + risco baixo)."
                    if status == "auto_executed"
                    else ""
                ),
            )

            conn.execute(
                """
                INSERT INTO temis_decisions (
                    decision_id, user_id, project_id, action, rationale,
                    risk_level, status, created_at, decided_at, feedback,
                    stage_at_submission, trust_score_at_submission,
                    consent_lgpd_at_submission, policy_rule, correlation_id,
                    pii_findings_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.decision_id,
                    decision.user_id,
                    decision.project_id,
                    decision.action,
                    decision.rationale,
                    decision.risk_level,
                    decision.status,
                    decision.created_at.isoformat(),
                    decision.decided_at.isoformat() if decision.decided_at else None,
                    decision.feedback,
                    profile.stage,
                    profile.trust_score,
                    1 if profile.consent_lgpd else 0,
                    policy_rule,
                    correlation_id,
                    json.dumps(combined_findings, ensure_ascii=False),
                ),
            )

            self._append_audit_in_conn(
                conn,
                decision_id=decision.decision_id,
                user_id=clean_user,
                event_type=(
                    "decision_auto_executed"
                    if status == "auto_executed"
                    else "decision_proposed"
                ),
                details={
                    "project_id": clean_project,
                    "risk_level": risk_level,
                    "status": status,
                    "policy_rule": policy_rule,
                    "stage": profile.stage,
                    "trust_score": profile.trust_score,
                    "consent_lgpd": profile.consent_lgpd,
                    "pii_redacted": bool(combined_findings),
                    "pii_findings": combined_findings,
                },
                recorded_at=now,
            )
            return decision, profile, policy_rule

        if self._shared_conn is not None:
            decision, profile, policy_rule = _persist(self._shared_conn)
            self._shared_conn.commit()
        else:
            with closing(self._connect()) as conn:
                decision, profile, policy_rule = _persist(conn)
                conn.commit()

        active_bus = bus if bus is not None else self._default_bus
        if active_bus is not None:
            topic = (
                "temis.decision.auto_executed"
                if decision.status == "auto_executed"
                else "temis.decision.proposed"
            )
            event = PantheonEvent(
                correlation_id=correlation_id,
                source="temis",
                topic=topic,
                priority=_RISK_TO_EVENT_PRIORITY[risk_level],
                project_id=decision.project_id,
                payload={
                    "decision_id": decision.decision_id,
                    "user_id": decision.user_id,
                    "action": decision.action,
                    "rationale": decision.rationale,
                    "risk_level": decision.risk_level,
                    "status": decision.status,
                    "stage": profile.stage,
                    "trust_score": profile.trust_score,
                    "consent_lgpd": profile.consent_lgpd,
                    "policy_rule": policy_rule,
                },
                metadata={
                    "governance_agent": "temis",
                    "pii_redacted_before_publish": bool(combined_findings),
                },
            )
            try:
                publish_result = await active_bus.publish(event)
                decision.event_published = bool(
                    publish_result.accepted and not publish_result.blocked
                )
            except Exception as exc:
                logger.warning("Falha ao publicar evento TÊMIS '%s': %s", topic, exc)
                decision.event_published = False

        return decision

    async def review_decision(
        self,
        decision_id: str,
        *,
        approved: bool,
        feedback: str = "",
        bus: MercurioEventBus | None = None,
    ) -> PendingDecision:
        """Registra aprovação ou rejeição humana de forma atômica, recalibra confiança e publica evento."""
        self._ensure_open()
        if not isinstance(approved, bool):
            raise TypeError("O campo 'approved' deve ser estritamente booleano (True ou False).")
        clean_id = _normalize_required_text(decision_id, "decision_id")
        raw_feedback = "" if feedback is None else str(feedback).strip()
        if raw_feedback:
            feedback_threats = self._sanitizer.detect_threats(raw_feedback, path="feedback")
            if feedback_threats:
                raise ValueError(
                    f"Feedback bloqueado pelo Heimdall por ameaça de segurança: {', '.join(feedback_threats)}."
                )
        sanitized_feedback, feedback_findings = self._sanitizer.sanitize_text(raw_feedback)
        now = _utc_now()

        def _apply_review(
            conn: sqlite3.Connection,
        ) -> tuple[PendingDecision, UserAutonomyProfile, UserAutonomyProfile, str]:
            row = conn.execute(
                "SELECT * FROM temis_decisions WHERE decision_id = ?",
                (clean_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Decisão '{clean_id}' não encontrada na base TÊMIS.")

            existing = self._row_to_decision(row)
            if existing.status != "pending":
                raise ValueError(
                    f"Decisão '{clean_id}' já foi finalizada com status '{existing.status}'."
                )

            existing_pii: list[str] = json.loads(str(row["pii_findings_json"] or "[]"))
            merged_pii = sorted(set(existing_pii + feedback_findings))

            correlation_id = str(row["correlation_id"])
            previous_profile = self._get_or_create_profile_in_conn(conn, existing.user_id)

            if approved:
                new_status: DecisionStatus = "approved"
                new_approvals = previous_profile.approvals + 1
                new_rejections = previous_profile.rejections
                new_consec_approvals = previous_profile.consecutive_approvals + 1
                new_consec_rejections = 0
                delta = _APPROVAL_DELTAS[existing.risk_level]
                new_trust = _clamp_trust(previous_profile.trust_score + delta)
            else:
                new_status = "rejected"
                new_approvals = previous_profile.approvals
                new_rejections = previous_profile.rejections + 1
                new_consec_approvals = 0
                new_consec_rejections = previous_profile.consecutive_rejections + 1
                base_penalty = _REJECTION_PENALTIES[existing.risk_level]
                streak_penalty = (
                    _CONSECUTIVE_REJECTION_EXTRA_PENALTY * (new_consec_rejections - 1)
                    if new_consec_rejections >= 2
                    else 0.0
                )
                delta = -(base_penalty + streak_penalty)
                new_trust = _clamp_trust(previous_profile.trust_score + delta)

            new_stage = self._compute_stage(
                current_stage=previous_profile.stage,
                trust_score=new_trust,
                approvals=new_approvals,
                consecutive_rejections=new_consec_rejections,
                consent_lgpd=previous_profile.consent_lgpd,
                was_rejected=not approved,
            )

            updated_decision = existing.model_copy(
                update={
                    "status": new_status,
                    "decided_at": now,
                    "feedback": sanitized_feedback,
                }
            )
            # Atualização condicional atômica contra corrida TOCTOU
            update_cur = conn.execute(
                """
                UPDATE temis_decisions
                SET status = ?, decided_at = ?, feedback = ?, pii_findings_json = ?
                WHERE decision_id = ? AND status = 'pending'
                """,
                (
                    updated_decision.status,
                    now.isoformat(),
                    updated_decision.feedback,
                    json.dumps(merged_pii, ensure_ascii=False),
                    updated_decision.decision_id,
                ),
            )
            if update_cur.rowcount != 1:
                raise ValueError(
                    f"Decisão '{clean_id}' já foi finalizada concorrentemente por outra transação."
                )

            updated_profile = previous_profile.model_copy(
                update={
                    "stage": new_stage,
                    "trust_score": new_trust,
                    "approvals": new_approvals,
                    "rejections": new_rejections,
                    "consecutive_approvals": new_consec_approvals,
                    "consecutive_rejections": new_consec_rejections,
                    "updated_at": now,
                }
            )
            self._save_profile_in_conn(conn, updated_profile)

            self._append_audit_in_conn(
                conn,
                decision_id=updated_decision.decision_id,
                user_id=updated_decision.user_id,
                event_type="decision_approved" if approved else "decision_rejected",
                details={
                    "approved": approved,
                    "feedback": sanitized_feedback,
                    "feedback_pii_redacted": bool(feedback_findings),
                    "trust_delta": round(delta, 4),
                    "previous_trust_score": previous_profile.trust_score,
                    "new_trust_score": updated_profile.trust_score,
                    "previous_stage": previous_profile.stage,
                    "new_stage": updated_profile.stage,
                    "consecutive_rejections": updated_profile.consecutive_rejections,
                },
                recorded_at=now,
            )
            return updated_decision, previous_profile, updated_profile, correlation_id

        if self._shared_conn is not None:
            decision, prev_profile, new_profile, correlation_id = _apply_review(
                self._shared_conn
            )
            self._shared_conn.commit()
        else:
            with closing(self._connect()) as conn:
                conn.isolation_level = None
                conn.execute("BEGIN IMMEDIATE")
                try:
                    decision, prev_profile, new_profile, correlation_id = _apply_review(conn)
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise

        active_bus = bus if bus is not None else self._default_bus
        if active_bus is not None:
            topic = "temis.decision.approved" if approved else "temis.decision.rejected"
            event = PantheonEvent(
                correlation_id=correlation_id,
                source="temis",
                topic=topic,
                priority=_RISK_TO_EVENT_PRIORITY[decision.risk_level],
                project_id=decision.project_id,
                payload={
                    "decision_id": decision.decision_id,
                    "user_id": decision.user_id,
                    "action": decision.action,
                    "risk_level": decision.risk_level,
                    "status": decision.status,
                    "feedback": decision.feedback,
                    "previous_stage": prev_profile.stage,
                    "stage": new_profile.stage,
                    "previous_trust_score": prev_profile.trust_score,
                    "trust_score": new_profile.trust_score,
                    "approvals": new_profile.approvals,
                    "rejections": new_profile.rejections,
                },
                metadata={
                    "governance_agent": "temis",
                    "stage_changed": prev_profile.stage != new_profile.stage,
                },
            )
            try:
                publish_result = await active_bus.publish(event)
                decision.event_published = bool(
                    publish_result.accepted and not publish_result.blocked
                )
            except Exception as exc:
                logger.warning("Falha ao publicar evento TÊMIS '%s': %s", topic, exc)
                decision.event_published = False

        return decision

    def list_pending(self, user_id: str | None = None) -> list[PendingDecision]:
        """Lista decisões aguardando confirmação humana (opcionalmente filtradas por usuário)."""
        self._ensure_open()
        if user_id is not None:
            clean_user = _normalize_required_text(user_id, "user_id")
            query = (
                "SELECT * FROM temis_decisions "
                "WHERE status = 'pending' AND user_id = ? "
                "ORDER BY created_at ASC, decision_id ASC"
            )
            params: tuple[Any, ...] = (clean_user,)
        else:
            query = (
                "SELECT * FROM temis_decisions "
                "WHERE status = 'pending' "
                "ORDER BY created_at ASC, decision_id ASC"
            )
            params = ()

        if self._shared_conn is not None:
            rows = self._shared_conn.execute(query, params).fetchall()
            return [self._row_to_decision(row) for row in rows]

        with closing(self._connect()) as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_decision(row) for row in rows]

    def get_decision(self, decision_id: str) -> PendingDecision:
        """Recupera uma decisão específica pelo identificador."""
        self._ensure_open()
        clean_id = _normalize_required_text(decision_id, "decision_id")
        query = "SELECT * FROM temis_decisions WHERE decision_id = ?"

        if self._shared_conn is not None:
            row = self._shared_conn.execute(query, (clean_id,)).fetchone()
        else:
            with closing(self._connect()) as conn:
                row = conn.execute(query, (clean_id,)).fetchone()

        if row is None:
            raise KeyError(f"Decisão '{clean_id}' não encontrada na base TÊMIS.")
        return self._row_to_decision(row)

    def explain_decision(self, decision_id: str) -> dict[str, Any]:
        """Gera explicação transparente e auditável sobre uma decisão proposta ou executada."""
        self._ensure_open()
        clean_id = _normalize_required_text(decision_id, "decision_id")

        def _load(
            conn: sqlite3.Connection,
        ) -> tuple[sqlite3.Row, UserAutonomyProfile, list[dict[str, Any]]]:
            row = conn.execute(
                "SELECT * FROM temis_decisions WHERE decision_id = ?",
                (clean_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Decisão '{clean_id}' não encontrada na base TÊMIS.")

            current_profile = self._get_or_create_profile_in_conn(conn, str(row["user_id"]))
            audit_rows = conn.execute(
                """
                SELECT event_type, details_json, recorded_at
                FROM temis_audit_log
                WHERE decision_id = ?
                ORDER BY id ASC
                """,
                (clean_id,),
            ).fetchall()
            audit_trail = [
                {
                    "event_type": str(a_row["event_type"]),
                    "details": json.loads(str(a_row["details_json"])),
                    "recorded_at": str(a_row["recorded_at"]),
                }
                for a_row in audit_rows
            ]
            return row, current_profile, audit_trail

        if self._shared_conn is not None:
            row, current_profile, audit_trail = _load(self._shared_conn)
        else:
            with closing(self._connect()) as conn:
                row, current_profile, audit_trail = _load(conn)

        decision = self._row_to_decision(row)
        stage_at_submission: AutonomyStage = row["stage_at_submission"]
        trust_at_submission = _clamp_trust(float(row["trust_score_at_submission"]))
        consent_at_submission = bool(row["consent_lgpd_at_submission"])
        policy_rule = str(row["policy_rule"])
        pii_findings: list[str] = json.loads(str(row["pii_findings_json"] or "[]"))

        auto_allowed = decision.status == "auto_executed"
        human_summary = self._build_human_summary(
            decision=decision,
            stage_at_submission=stage_at_submission,
            consent_at_submission=consent_at_submission,
            policy_rule=policy_rule,
        )

        return {
            "decision_id": decision.decision_id,
            "user_id": decision.user_id,
            "project_id": decision.project_id,
            "action": decision.action,
            "rationale": decision.rationale,
            "risk_level": decision.risk_level,
            "status": decision.status,
            "created_at": decision.created_at.isoformat(),
            "decided_at": decision.decided_at.isoformat() if decision.decided_at else None,
            "feedback": decision.feedback,
            "autonomy_context": {
                "stage_at_submission": stage_at_submission,
                "stage_guidance": _STAGE_DESCRIPTIONS[stage_at_submission],
                "trust_score_at_submission": trust_at_submission,
                "consent_lgpd_at_submission": consent_at_submission,
                "current_stage": current_profile.stage,
                "current_trust_score": current_profile.trust_score,
                "current_consent_lgpd": current_profile.consent_lgpd,
            },
            "policy_evaluation": {
                "policy_rule": policy_rule,
                "auto_execution_allowed": auto_allowed,
                "requires_human_confirmation": not auto_allowed,
                "lgpd_compliant": consent_at_submission or not auto_allowed,
                "pii_redacted": bool(pii_findings),
                "pii_findings": pii_findings,
            },
            "human_summary": human_summary,
            "audit_trail": audit_trail,
        }

    @staticmethod
    def _build_human_summary(
        *,
        decision: PendingDecision,
        stage_at_submission: AutonomyStage,
        consent_at_submission: bool,
        policy_rule: str,
    ) -> str:
        if decision.status == "auto_executed":
            return (
                f"Ação '{decision.action}' foi auto-executada com trilha auditável porque o "
                f"usuário estava no estágio '{stage_at_submission}', com consentimento LGPD ativo "
                f"e risco classificado como '{decision.risk_level}'. Motivo do ZIOS: {decision.rationale}"
            )
        if policy_rule == "lgpd_consent_required" or not consent_at_submission:
            reason_clause = (
                "o consentimento LGPD ainda não foi concedido, exigindo confirmação humana explícita"
            )
        elif decision.risk_level == "high":
            reason_clause = (
                "ações de risco alto sempre exigem supervisão e aprovação humana sob a política TÊMIS"
            )
        else:
            reason_clause = (
                f"no estágio '{stage_at_submission}' para risco '{decision.risk_level}', "
                "a TÊMIS exige confirmação humana antes da execução"
            )

        status_suffix = (
            "Aguardando sua aprovação ou rejeição."
            if decision.status == "pending"
            else f"Decisão finalizada com status '{decision.status}'."
        )
        return (
            f"Ação '{decision.action}' foi encaminhada para revisão porque {reason_clause}. "
            f"Motivo do ZIOS: {decision.rationale}. {status_suffix}"
        )

    def get_audit_trail(
        self,
        *,
        user_id: str | None = None,
        decision_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Consulta a trilha de auditoria persistida em ordem cronológica."""
        self._ensure_open()
        safe_limit = max(1, min(int(limit), 500))
        clauses: list[str] = []
        params: list[Any] = []
        if user_id is not None:
            clauses.append("user_id = ?")
            params.append(_normalize_required_text(user_id, "user_id"))
        if decision_id is not None:
            clauses.append("decision_id = ?")
            params.append(_normalize_required_text(decision_id, "decision_id"))

        where_sql = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        query = (
            "SELECT id, decision_id, user_id, event_type, details_json, recorded_at "
            f"FROM temis_audit_log {where_sql}"
            "ORDER BY id ASC LIMIT ?"
        )
        params.append(safe_limit)

        if self._shared_conn is not None:
            rows = self._shared_conn.execute(query, tuple(params)).fetchall()
        else:
            with closing(self._connect()) as conn:
                rows = conn.execute(query, tuple(params)).fetchall()

        return [
            {
                "id": int(row["id"]),
                "decision_id": row["decision_id"],
                "user_id": str(row["user_id"]),
                "event_type": str(row["event_type"]),
                "details": json.loads(str(row["details_json"])),
                "recorded_at": str(row["recorded_at"]),
            }
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Telemetria AAR (Autonomy Acceptance Rate) & Promoção/Rebaixamento
    # ------------------------------------------------------------------
    async def record_aar_event(
        self,
        *,
        user_id: str,
        pattern_key: str,
        event_type: AarEventType,
        project_id: str = "pantheon-io",
        decision_id: str | None = None,
        notes: str = "",
        bus: MercurioEventBus | None = None,
    ) -> dict[str, Any]:
        """Registra evento AAR (`proposta_gerada`, `confirmada_sem_edicao`, `editada_pelo_usuario`, `rejeitada`)
        e aplica promoção (>90% sem edição em >=10 ocorrências) ou rebaixamento imediato (1 rejeição autônoma).
        """
        self._ensure_open()
        clean_user = _normalize_required_text(user_id, "user_id")
        clean_pattern = _normalize_required_text(pattern_key, "pattern_key").lower()
        clean_project = _normalize_required_text(project_id, "project_id")
        if event_type not in _VALID_AAR_EVENTS:
            raise ValueError(f"event_type inválido: '{event_type}'. Use {sorted(_VALID_AAR_EVENTS)}.")

        if self._sanitizer.detect_threats(
            {"user_id": clean_user, "pattern_key": clean_pattern, "project_id": clean_project, "notes": notes}
        ):
            raise ValueError("Entrada AAR bloqueada pelo Heimdall por padrão de ameaça.")
        clean_notes, _ = self._sanitizer.sanitize_text(notes or "")
        clean_user, _ = self._sanitizer.sanitize_text(clean_user)
        now_iso = _utc_now().isoformat()

        def _tx(conn: sqlite3.Connection) -> tuple[int, str, str, int, int, float]:
            row = conn.execute(
                "SELECT mode, last_demotion_event_id, demotions FROM temis_pattern_autonomy "
                "WHERE user_id = ? AND pattern_key = ?",
                (clean_user, clean_pattern),
            ).fetchone()
            prev_mode = str(row["mode"]) if row else "require_confirmation"
            last_demotion_id = int(row["last_demotion_event_id"]) if row else 0
            demotions = int(row["demotions"]) if row else 0

            cur = conn.execute(
                "INSERT INTO temis_aar_events "
                "(user_id, pattern_key, event_type, project_id, decision_id, mode_at_event, notes, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (clean_user, clean_pattern, event_type, clean_project, decision_id, prev_mode, clean_notes, now_iso),
            )
            event_row_id = int(cur.lastrowid or 0)

            counts_rows = conn.execute(
                "SELECT event_type, COUNT(*) AS cnt FROM temis_aar_events "
                "WHERE user_id = ? AND pattern_key = ? AND id > ? GROUP BY event_type",
                (clean_user, clean_pattern, last_demotion_id),
            ).fetchall()
            counts = {str(r["event_type"]): int(r["cnt"]) for r in counts_rows}
            confirmed_clean = counts.get("confirmada_sem_edicao", 0)
            edited = counts.get("editada_pelo_usuario", 0)
            rejected = counts.get("rejeitada", 0)
            reviewed = confirmed_clean + edited + rejected
            aar_rate = (confirmed_clean / reviewed) if reviewed > 0 else 0.0

            new_mode = prev_mode
            promoted_at: str | None = None
            demoted_at: str | None = None

            if event_type == "rejeitada" and prev_mode == "autonomous_silent":
                # 1 rejeição em modo autônomo -> rebaixamento imediato
                new_mode = "require_confirmation"
                last_demotion_id = event_row_id
                demotions += 1
                demoted_at = now_iso
            elif (
                prev_mode != "autonomous_silent"
                and confirmed_clean >= AAR_PROMOTION_MIN_OCCURRENCES
                and aar_rate > AAR_PROMOTION_MIN_RATE
            ):
                new_mode = "autonomous_silent"
                promoted_at = now_iso

            conn.execute(
                "INSERT INTO temis_pattern_autonomy "
                "(user_id, pattern_key, mode, last_demotion_event_id, demotions, promoted_at, demoted_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(user_id, pattern_key) DO UPDATE SET "
                "mode = excluded.mode, "
                "last_demotion_event_id = excluded.last_demotion_event_id, "
                "demotions = excluded.demotions, "
                "promoted_at = COALESCE(excluded.promoted_at, temis_pattern_autonomy.promoted_at), "
                "demoted_at = COALESCE(excluded.demoted_at, temis_pattern_autonomy.demoted_at), "
                "updated_at = excluded.updated_at",
                (clean_user, clean_pattern, new_mode, last_demotion_id, demotions, promoted_at, demoted_at, now_iso),
            )
            conn.commit()
            return event_row_id, prev_mode, new_mode, confirmed_clean, reviewed, round(aar_rate, 4)

        if self._shared_conn is not None:
            ev_id, prev_mode, new_mode, confirmed_clean, reviewed, aar_rate = _tx(self._shared_conn)
        else:
            with closing(self._connect()) as conn:
                ev_id, prev_mode, new_mode, confirmed_clean, reviewed, aar_rate = _tx(conn)

        transition: str | None = None
        if prev_mode != new_mode:
            transition = "promoted_to_autonomous_silent" if new_mode == "autonomous_silent" else "demoted_to_require_confirmation"

        active_bus = bus if bus is not None else self._default_bus
        event_published = False
        if active_bus is not None:
            topic = (
                "temis.autonomy.demoted"
                if transition == "demoted_to_require_confirmation"
                else ("temis.autonomy.promoted" if transition == "promoted_to_autonomous_silent" else "temis.aar.recorded")
            )
            priority: EventPriority = "high" if transition == "demoted_to_require_confirmation" else "normal"
            pub = await active_bus.publish(
                PantheonEvent(
                    correlation_id=f"temis-aar-{ev_id:06d}",
                    source="temis",
                    topic=topic,
                    priority=priority,
                    project_id=clean_project,
                    payload={
                        "user_id": clean_user,
                        "pattern_key": clean_pattern,
                        "event_type": event_type,
                        "previous_mode": prev_mode,
                        "current_mode": new_mode,
                        "transition": transition,
                        "window_confirmed_without_edit": confirmed_clean,
                        "window_reviewed": reviewed,
                        "window_aar_unmodified": aar_rate,
                    },
                    metadata={"agent": "temis", "aar_event_id": ev_id},
                )
            )
            event_published = bool(pub.accepted and not pub.blocked)

        return {
            "event_id": ev_id,
            "user_id": clean_user,
            "pattern_key": clean_pattern,
            "event_type": event_type,
            "previous_mode": prev_mode,
            "current_mode": new_mode,
            "transition": transition,
            "window_confirmed_without_edit": confirmed_clean,
            "window_reviewed": reviewed,
            "window_aar_unmodified_pct": round(aar_rate * 100.0, 2),
            "event_published": event_published,
        }

    def aar_summary(self, *, user_id: str | None = None, limit: int = 30) -> dict[str, Any]:
        """Retorna métricas consolidadas de Taxa de Aceitação de Autonomia (AAR) e estado por padrão."""
        self._ensure_open()
        safe_limit = max(1, min(int(limit), 200))
        params: tuple[Any, ...] = ()
        where = ""
        if user_id is not None:
            where = "WHERE user_id = ? "
            params = (_normalize_required_text(user_id, "user_id"),)

        def _read(conn: sqlite3.Connection) -> dict[str, Any]:
            totals_rows = conn.execute(
                f"SELECT event_type, COUNT(*) AS cnt FROM temis_aar_events {where}GROUP BY event_type",
                params,
            ).fetchall()
            counts = {k: 0 for k in sorted(_VALID_AAR_EVENTS)}
            for r in totals_rows:
                counts[str(r["event_type"])] = int(r["cnt"])

            reviewed = counts["confirmada_sem_edicao"] + counts["editada_pelo_usuario"] + counts["rejeitada"]
            aar_unmodified_pct = round((counts["confirmada_sem_edicao"] / reviewed) * 100.0, 2) if reviewed else 0.0
            aar_accepted_pct = round(((counts["confirmada_sem_edicao"] + counts["editada_pelo_usuario"]) / reviewed) * 100.0, 2) if reviewed else 0.0

            pat_rows = conn.execute(
                f"SELECT user_id, pattern_key, mode, last_demotion_event_id, demotions, promoted_at, demoted_at, updated_at "
                f"FROM temis_pattern_autonomy {where}ORDER BY updated_at DESC",
                params,
            ).fetchall()
            patterns: list[dict[str, Any]] = []
            for p in pat_rows:
                win_rows = conn.execute(
                    "SELECT event_type, COUNT(*) AS cnt FROM temis_aar_events "
                    "WHERE user_id = ? AND pattern_key = ? AND id > ? GROUP BY event_type",
                    (p["user_id"], p["pattern_key"], int(p["last_demotion_event_id"])),
                ).fetchall()
                wc = {str(r["event_type"]): int(r["cnt"]) for r in win_rows}
                w_conf = wc.get("confirmada_sem_edicao", 0)
                w_rev = w_conf + wc.get("editada_pelo_usuario", 0) + wc.get("rejeitada", 0)
                patterns.append(
                    {
                        "user_id": str(p["user_id"]),
                        "pattern_key": str(p["pattern_key"]),
                        "mode": str(p["mode"]),
                        "window_confirmed_without_edit": w_conf,
                        "window_reviewed": w_rev,
                        "window_aar_unmodified_pct": round((w_conf / w_rev) * 100.0, 2) if w_rev else 0.0,
                        "demotions": int(p["demotions"]),
                        "promoted_at": p["promoted_at"],
                        "demoted_at": p["demoted_at"],
                    }
                )

            rec_rows = conn.execute(
                f"SELECT id, user_id, pattern_key, event_type, project_id, mode_at_event, notes, recorded_at "
                f"FROM temis_aar_events {where}ORDER BY id DESC LIMIT ?",
                (*params, safe_limit),
            ).fetchall()
            recent = [
                {
                    "id": int(r["id"]),
                    "user_id": str(r["user_id"]),
                    "pattern_key": str(r["pattern_key"]),
                    "event_type": str(r["event_type"]),
                    "project_id": str(r["project_id"]),
                    "mode_at_event": str(r["mode_at_event"]),
                    "notes": str(r["notes"]),
                    "recorded_at": str(r["recorded_at"]),
                }
                for r in rec_rows
            ]
            return {
                "counts": counts,
                "reviewed_total": reviewed,
                "aar_unmodified_pct": aar_unmodified_pct,
                "aar_accepted_pct": aar_accepted_pct,
                "promotion_rule": {
                    "min_confirmed_without_edit": AAR_PROMOTION_MIN_OCCURRENCES,
                    "min_unmodified_rate_pct": round(AAR_PROMOTION_MIN_RATE * 100.0, 1),
                    "demote_on_single_autonomous_rejection": True,
                },
                "patterns": patterns,
                "recent_events": recent,
            }

        if self._shared_conn is not None:
            return _read(self._shared_conn)
        with closing(self._connect()) as conn:
            return _read(conn)
