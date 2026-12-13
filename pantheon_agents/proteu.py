"""PROTEU — Adaptador Polimórfico de Protocolos & Schemas do Pantheon IO.

Arquétipo: Mística / Caçador de Marte / Mutano / Metamorfo.
Tradução segura e determinística entre contratos externos do ecossistema Pantheon IO
(`hemera_student_event`, `lyv_social_post`, `whatsapp_webhook`, `github_push_webhook`,
`rpg_turn_action`) e o envelope canônico `PantheonEvent`, com registro de adaptadores
customizados, blindagem Heimdall antes e depois da transformação e publicação segura
no `MercurioEventBus` (`source="proteu"`, tópico `proteu.contract.adapted`).
"""

from __future__ import annotations

import copy
import math
import re
from collections import deque
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from heimdall.sanitization import MASK
from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, MercurioEventBus, PantheonEvent

PROTEU_SOURCE = "proteu"
PROTEU_ADAPTED_TOPIC = "proteu.contract.adapted"
DEFAULT_PROJECT_ID = "pantheon-io"
DEFAULT_MAX_HISTORY = 200
MAX_PAYLOAD_DEPTH = 16
MAX_PAYLOAD_NODES = 2000
MAX_PATH_SEGMENTS = 12

CoercionType = Literal["str", "int", "float", "bool", "lower", "upper", "strip"]

_FORMAT_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,63}\Z")
_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}\Z")
_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,31}\Z")
_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}\Z")
_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,128}\Z")
_FORBIDDEN_SEGMENTS = frozenset({"__proto__", "prototype", "constructor"})
_TRUTHY_STRINGS = frozenset({"true", "1", "yes", "sim", "on"})
_FALSY_STRINGS = frozenset({"false", "0", "no", "nao", "não", "off", ""})
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_REDACTED_TOKEN_RE = re.compile(r"\[REDACTED(?:_[A-Z0-9]+)?\]")


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_format_name(value: str, field_name: str) -> str:
    if not isinstance(value, str) or _CONTROL_CHAR_RE.search(value):
        raise ValueError(f"Formato inválido em '{field_name}': use [a-z0-9_.:-].")
    clean = value.strip().lower()
    if not _FORMAT_RE.match(clean):
        raise ValueError(f"Formato inválido em '{field_name}': use [a-z0-9_.:-].")
    return clean


def _validate_dot_path(path: str, field_name: str) -> str:
    if not isinstance(path, str) or _CONTROL_CHAR_RE.search(path):
        raise ValueError(f"Dot-path inválido em '{field_name}': '{path}'.")
    clean = path.strip()
    if not clean or ".." in clean:
        raise ValueError(f"Dot-path inválido em '{field_name}': '{path}'.")
    segments = clean.split(".")
    if len(segments) > MAX_PATH_SEGMENTS:
        raise ValueError(f"Dot-path excede limite de {MAX_PATH_SEGMENTS} segmentos: '{path}'.")
    for seg in segments:
        if not _PATH_SEGMENT_RE.match(seg) or seg.startswith("__") or seg.lower() in _FORBIDDEN_SEGMENTS:
            raise ValueError(f"Segmento proibido '{seg}' no dot-path '{path}'.")
    return clean


def _clone_bounded(
    node: Any,
    *,
    max_depth: int = MAX_PAYLOAD_DEPTH,
    max_nodes: int = MAX_PAYLOAD_NODES,
    sanitizer: HeimdallSanitizer | None = None,
    _depth: int = 0,
    _seen: set[int] | None = None,
    _counter: list[int] | None = None,
    _key_pii_flag: list[bool] | None = None,
) -> Any:
    """Clona estrutura garantindo limite de profundidade, nós, ausência de ciclos e chaves/tipos seguros."""
    if _depth > max_depth:
        raise ValueError("payload_max_depth_exceeded")
    counter = _counter if _counter is not None else [0]
    counter[0] += 1
    if counter[0] > max_nodes:
        raise ValueError("payload_max_nodes_exceeded")

    if node is None or isinstance(node, (bool, int, str)):
        return node
    if isinstance(node, float):
        if not math.isfinite(node):
            raise ValueError("payload_non_finite_float")
        return node
    if isinstance(node, (bytes, bytearray)):
        return bytes(node).decode("utf-8", errors="replace")
    if isinstance(node, (range, memoryview)):
        raise ValueError("unsupported_payload_type")

    seen = _seen if _seen is not None else set()
    is_map = isinstance(node, Mapping)
    is_set = isinstance(node, (set, frozenset))
    is_seq = isinstance(node, (list, tuple))
    if not is_map and not is_seq and not is_set:
        try:
            return copy.deepcopy(node)
        except Exception as exc:
            raise ValueError("unsupported_payload_type") from exc

    obj_id = id(node)
    if obj_id in seen:
        raise ValueError("payload_cycle_detected")
    seen.add(obj_id)
    try:
        if is_map:
            out: dict[str, Any] = {}
            for k, v in node.items():
                key_str = str(k)
                if _CONTROL_CHAR_RE.search(key_str):
                    raise ValueError("malicious_payload_key")
                low_key = key_str.strip().lower()
                if low_key.startswith("__") or low_key in _FORBIDDEN_SEGMENTS:
                    raise ValueError("forbidden_payload_key")
                if sanitizer is not None:
                    if sanitizer.detect_threats({"key": key_str}) or sanitizer.detect_threats({key_str: ""}):
                        raise ValueError("malicious_payload_key")
                    clean_k, findings = sanitizer.sanitize_text(key_str)
                    if findings and _key_pii_flag is not None:
                        _key_pii_flag[0] = True
                    key_str = clean_k
                out[key_str] = _clone_bounded(
                    v,
                    max_depth=max_depth,
                    max_nodes=max_nodes,
                    sanitizer=sanitizer,
                    _depth=_depth + 1,
                    _seen=seen,
                    _counter=counter,
                    _key_pii_flag=_key_pii_flag,
                )
            return out
        items = sorted(node, key=str) if is_set else node
        return [
            _clone_bounded(
                item,
                max_depth=max_depth,
                max_nodes=max_nodes,
                sanitizer=sanitizer,
                _depth=_depth + 1,
                _seen=seen,
                _counter=counter,
                _key_pii_flag=_key_pii_flag,
            )
            for item in items
        ]
    finally:
        seen.remove(obj_id)


def _get_by_path(data: Mapping[str, Any], path: str) -> tuple[bool, Any]:
    current: Any = data
    for seg in path.split("."):
        if isinstance(current, Mapping) and seg in current:
            current = current[seg]
        else:
            return False, None
    return True, current


def _set_by_path(target: dict[str, Any], path: str, value: Any) -> None:
    segments = path.split(".")
    cursor: dict[str, Any] = target
    for seg in segments[:-1]:
        if seg not in cursor:
            nxt: dict[str, Any] = {}
            cursor[seg] = nxt
            cursor = nxt
        else:
            nxt_existing = cursor[seg]
            if not isinstance(nxt_existing, dict):
                raise ValueError(f"Colisão de tipo no dot-path '{path}' em '{seg}'.")
            cursor = nxt_existing
    leaf = segments[-1]
    if leaf in cursor and isinstance(cursor[leaf], dict) and not isinstance(value, dict):
        raise ValueError(f"Colisão de tipo no dot-path '{path}': '{leaf}' já é objeto.")
    cursor[leaf] = value


def _collect_leaf_paths(data: Mapping[str, Any], prefix: str = "") -> list[str]:
    paths: list[str] = []
    for key, value in data.items():
        child = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, Mapping) and value:
            paths.extend(_collect_leaf_paths(value, child))
        else:
            paths.append(child)
    return sorted(paths)


def _preserve_case_redacted(text: str, *, mode: Literal["lower", "upper"]) -> str:
    transform = str.lower if mode == "lower" else str.upper
    parts: list[str] = []
    last = 0
    for match in _REDACTED_TOKEN_RE.finditer(text):
        parts.append(transform(text[last : match.start()]))
        parts.append(match.group(0))
        last = match.end()
    parts.append(transform(text[last:]))
    return "".join(parts)


def _apply_coercion(value: Any, coercion: CoercionType | None) -> Any:
    if coercion is None or value is None:
        return value
    if isinstance(value, str) and value.strip() == MASK and coercion in {"str", "lower", "upper", "strip"}:
        return value.strip() if coercion == "strip" else value
    if coercion == "str":
        return str(value)
    if coercion == "strip":
        return str(value).strip()
    if coercion == "lower":
        return _preserve_case_redacted(str(value), mode="lower")
    if coercion == "upper":
        return _preserve_case_redacted(str(value), mode="upper")
    if coercion == "int":
        if isinstance(value, bool):
            raise ValueError("Valor booleano não é permitido na coerção 'int'.")
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            if not math.isfinite(value) or not value.is_integer():
                raise ValueError("Valor float inválido para coerção 'int'.")
            return int(value)
        if isinstance(value, str):
            return int(value.strip())
        raise ValueError(f"Tipo inválido para coerção 'int': {type(value).__name__}.")
    if coercion == "float":
        if isinstance(value, bool):
            raise ValueError("Valor booleano não é permitido na coerção 'float'.")
        try:
            num = float(value.strip()) if isinstance(value, str) else float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Valor inválido para coerção 'float': {value!r}.") from exc
        if not math.isfinite(num):
            raise ValueError("Valor não finito para coerção 'float'.")
        return num
    if coercion == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Valor não finito para coerção 'bool'.")
            if value in (0, 1):
                return bool(value)
            raise ValueError(f"Valor numérico inválido para coerção 'bool': {value!r}.")
        token = str(value).strip().lower()
        if token in _TRUTHY_STRINGS:
            return True
        if token in _FALSY_STRINGS:
            return False
        raise ValueError(f"Valor booleano inválido: '{value}'.")
    raise ValueError(f"Coerção não suportada: '{coercion}'.")


def _neutralize_reason(reason: str, sanitizer: HeimdallSanitizer | None = None) -> str:
    raw = str(reason or "")
    # Keep only the safe threat code/label (before first ':') when Heimdall flags an attacker key
    label = raw.split(":", 1)[0] if ":" in raw else raw
    clean = _CONTROL_CHAR_RE.sub("", label).replace("..", "[redacted]").strip()
    if sanitizer is not None:
        clean = sanitizer.sanitize_text(clean)[0]
        if sanitizer.detect_threats({"reason": clean}):
            return "security_policy_blocked"
    return (clean or "security_policy_blocked")[:120]


class SchemaMappingRule(BaseModel):
    """Regra individual de mapeamento seguro entre dot-paths com coerção opcional."""

    model_config = ConfigDict(extra="forbid")

    source_path: str = Field(..., min_length=1)
    target_path: str = Field(..., min_length=1)
    default: Any = None
    coercion: CoercionType | None = None
    required: bool = False

    @field_validator("source_path", "target_path")
    @classmethod
    def _check_paths(cls, value: str, info: Any) -> str:
        return _validate_dot_path(value, str(info.field_name))

    @field_validator("default")
    @classmethod
    def _check_default(cls, value: Any) -> Any:
        return _clone_bounded(value)


class ContractAdapterSpec(BaseModel):
    """Especificação declarativa de adaptação direcional entre dois contratos."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=96)
    source_format: str = Field(..., min_length=1, max_length=64)
    target_format: str = Field(..., min_length=1, max_length=64)
    version: str = Field(default="1.0.0", min_length=1, max_length=32)
    description: str = Field(default="", max_length=256)
    rules: list[SchemaMappingRule] = Field(..., min_length=1)
    static_fields: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not isinstance(value, str) or _CONTROL_CHAR_RE.search(value):
            raise ValueError("Nome de adaptador inválido.")
        clean = value.strip()
        if not _NAME_RE.match(clean) or ".." in clean:
            raise ValueError("Nome de adaptador inválido: use [A-Za-z0-9_.:-].")
        return clean

    @field_validator("version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        if not isinstance(value, str) or _CONTROL_CHAR_RE.search(value):
            raise ValueError("Versão de adaptador inválida.")
        clean = value.strip()
        if not _VERSION_RE.match(clean) or ".." in clean:
            raise ValueError("Versão de adaptador inválida.")
        return clean

    @field_validator("source_format", "target_format")
    @classmethod
    def _check_formats(cls, value: str, info: Any) -> str:
        return _validate_format_name(value, str(info.field_name))

    @field_validator("static_fields")
    @classmethod
    def _check_static_fields(cls, value: dict[str, Any]) -> dict[str, Any]:
        for path in value:
            _validate_dot_path(path, "static_fields")
        return _clone_bounded(value)

    @model_validator(mode="after")
    def _forbid_identity_cycle(self) -> ContractAdapterSpec:
        if self.source_format == self.target_format:
            raise ValueError("source_format e target_format devem ser distintos para evitar ciclos.")
        all_targets = list(self.static_fields.keys()) + [r.target_path for r in self.rules]
        for idx, p1 in enumerate(all_targets):
            for p2 in all_targets[idx + 1 :]:
                if p1.startswith(f"{p2}.") or p2.startswith(f"{p1}."):
                    raise ValueError(f"Conflito de prefixo entre target_paths: '{p1}' e '{p2}'.")
        return self


class AdaptationReport(BaseModel):
    """Relatório estruturado e auditável de uma adaptação executada pelo PROTEU."""

    model_config = ConfigDict(extra="forbid")

    source_format: str = Field(..., min_length=1)
    target_format: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    correlation_id: str = Field(..., min_length=8)
    transformed_payload: dict[str, Any] = Field(default_factory=dict)
    mapped_fields: int = Field(default=0, ge=0)
    unmapped_fields: list[str] = Field(default_factory=list)
    pii_redacted: bool = False
    blocked: bool = False
    block_reasons: list[str] = Field(default_factory=list)
    event_published: bool = False


_BUILTIN_CONTRACTS: tuple[tuple[str, str, tuple[tuple[str, str, CoercionType | None, Any], ...]], ...] = (
    ("hemera_student_event", "hemera.student.event", (
        ("student.id", "payload.student_id", "str", None),
        ("student.name", "payload.student_name", "strip", None),
        ("student.email", "payload.actor_contact", "lower", None),
        ("course.id", "payload.course_id", "str", None),
        ("event_type", "payload.action", "lower", "progress_updated"),
        ("progress_pct", "payload.progress_pct", "float", 0.0),
        ("occurred_at", "metadata.occurred_at", "str", None),
    )),
    ("lyv_social_post", "lyv.social.post", (
        ("post_id", "payload.post_id", "str", None),
        ("author.handle", "payload.author_handle", "lower", None),
        ("author.email", "payload.author_contact", "lower", None),
        ("content.text", "payload.content", "strip", None),
        ("content.language", "payload.language", "lower", "pt-br"),
        ("metrics.likes", "payload.likes", "int", 0),
        ("visibility", "metadata.visibility", "lower", "public"),
    )),
    ("whatsapp_webhook", "whatsapp.message.received", (
        ("message.id", "payload.message_id", "str", None),
        ("sender.phone", "payload.sender_phone", "strip", None),
        ("sender.name", "payload.sender_name", "strip", None),
        ("message.body", "payload.text", "strip", None),
        ("message.type", "payload.message_type", "lower", "text"),
        ("channel.phone_number_id", "metadata.channel_id", "str", None),
        ("timestamp", "metadata.timestamp", "str", None),
    )),
    ("github_push_webhook", "github.push.received", (
        ("repository.full_name", "payload.repository", "strip", None),
        ("ref", "payload.git_ref", "strip", None),
        ("after", "payload.commit_sha", "strip", None),
        ("pusher.name", "payload.actor_name", "strip", None),
        ("pusher.email", "payload.actor_contact", "lower", None),
        ("head_commit.message", "payload.commit_message", "strip", None),
        ("forced", "metadata.forced", "bool", False),
    )),
    ("rpg_turn_action", "rpg.turn.action", (
        ("campaign_id", "payload.campaign_id", "str", None),
        ("turn_number", "payload.turn_number", "int", 1),
        ("character.id", "payload.character_id", "str", None),
        ("character.name", "payload.character_name", "strip", None),
        ("action.type", "payload.action_type", "lower", "move"),
        ("action.target", "payload.target_id", "str", None),
        ("action.roll", "payload.dice_roll", "int", 0),
        ("action.critical", "metadata.critical", "bool", False),
    )),
)


def _build_default_adapters() -> list[ContractAdapterSpec]:
    """Gera os 10 adaptadores nativos bidirecionais (`↔ pantheon_event`) do Pantheon IO."""
    adapters: list[ContractAdapterSpec] = []
    for ext, topic, specs in _BUILTIN_CONTRACTS:
        adapters.append(ContractAdapterSpec(
            name=f"{ext}_to_pantheon_event",
            source_format=ext,
            target_format="pantheon_event",
            description=f"Converte '{ext}' para o envelope canônico PantheonEvent.",
            static_fields={"source": "external", "topic": topic, "priority": "normal"},
            rules=[SchemaMappingRule(source_path=s, target_path=t, coercion=c, default=d) for s, t, c, d in specs],
        ))
        adapters.append(ContractAdapterSpec(
            name=f"pantheon_event_to_{ext}",
            source_format="pantheon_event",
            target_format=ext,
            description=f"Converte envelope canônico PantheonEvent para '{ext}'.",
            rules=[SchemaMappingRule(source_path=t, target_path=s, coercion=c, default=d) for s, t, c, d in specs],
        ))
    return adapters


@runtime_checkable
class ProteuAgentProtocol(Protocol):
    """Interface formal do agente PROTEU (adaptador polimórfico de contratos)."""

    def register_adapter(self, spec: ContractAdapterSpec) -> ContractAdapterSpec: ...
    def list_adapters(self) -> list[ContractAdapterSpec]: ...
    def recent_adaptations(self, limit: int = 20) -> list[AdaptationReport]: ...

    async def adapt(
        self,
        payload: Mapping[str, Any],
        *,
        source_format: str,
        target_format: str = "pantheon_event",
        project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
        strict_security: bool = True,
    ) -> AdaptationReport: ...


class ProteuAdapterAgent:
    """Adaptador polimórfico de schemas e protocolos blindado pelo Heimdall."""

    def __init__(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        max_history: int = DEFAULT_MAX_HISTORY,
        max_depth: int = MAX_PAYLOAD_DEPTH,
    ) -> None:
        if not _is_strict_int(max_history) or max_history < 1:
            raise ValueError("max_history deve ser um inteiro positivo.")
        if not _is_strict_int(max_depth) or max_depth < 1:
            raise ValueError("max_depth deve ser um inteiro positivo.")
        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.max_depth = max_depth
        self._adapters: dict[tuple[str, str], ContractAdapterSpec] = {}
        self._history: deque[AdaptationReport] = deque(maxlen=max_history)
        for spec in _build_default_adapters():
            self.register_adapter(spec)

    def register_adapter(self, spec: ContractAdapterSpec) -> ContractAdapterSpec:
        """Registra ou atualiza um adaptador direcional retornando cópia defensiva."""
        validated = ContractAdapterSpec.model_validate(spec.model_dump())
        self._adapters[(validated.source_format, validated.target_format)] = validated
        return validated.model_copy(deep=True)

    def list_adapters(self) -> list[ContractAdapterSpec]:
        """Lista todos os adaptadores registrados em ordem determinística."""
        return [self._adapters[k].model_copy(deep=True) for k in sorted(self._adapters)]

    def recent_adaptations(self, limit: int = 20) -> list[AdaptationReport]:
        """Retorna relatórios recentes do histórico circular com cópias defensivas."""
        if not _is_strict_int(limit) or limit < 1:
            raise ValueError("limit deve ser um inteiro positivo.")
        return [item.model_copy(deep=True) for item in list(self._history)[-limit:]]

    def _sanitize_project_id(self, project_id: str) -> str:
        if not isinstance(project_id, str) or _CONTROL_CHAR_RE.search(project_id):
            raise ValueError("project_id inválido: caracteres de controle não são permitidos.")
        clean = project_id.strip()
        if not clean:
            return DEFAULT_PROJECT_ID
        if ".." in clean or not _PROJECT_ID_RE.match(clean):
            raise ValueError("project_id inválido: use apenas [A-Za-z0-9_.:-].")
        if self.sanitizer.detect_threats({"project_id": clean}):
            raise ValueError("project_id bloqueado pelo Heimdall.")
        redacted, findings = self.sanitizer.sanitize_text(clean)
        if findings:
            raise ValueError("project_id não pode conter PII.")
        return redacted

    def _sanitize_correlation_id(self, correlation_id: str | None) -> str:
        if correlation_id is None:
            return f"proteu-{uuid4().hex[:12]}"
        if not isinstance(correlation_id, str) or _CONTROL_CHAR_RE.search(correlation_id):
            return f"proteu-{uuid4().hex[:12]}"
        clean = correlation_id.strip()
        if (
            not _CORRELATION_ID_RE.match(clean)
            or ".." in clean
            or self.sanitizer.detect_threats({"correlation_id": clean})
        ):
            return f"proteu-{uuid4().hex[:12]}"
        _, findings = self.sanitizer.sanitize_text(clean)
        if findings:
            return f"proteu-{uuid4().hex[:12]}"
        return clean

    async def adapt(
        self,
        payload: Mapping[str, Any],
        *,
        source_format: str,
        target_format: str = "pantheon_event",
        project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
        strict_security: bool = True,
    ) -> AdaptationReport:
        """Traduz payload entre contratos com blindagem Heimdall antes e depois."""
        if not isinstance(payload, Mapping):
            raise TypeError("payload deve ser um Mapping (dict).")
        src = _validate_format_name(source_format, "source_format")
        dst = _validate_format_name(target_format, "target_format")
        proj = self._sanitize_project_id(project_id)
        corr = self._sanitize_correlation_id(correlation_id)

        spec = self._adapters.get((src, dst))
        if spec is None:
            raise KeyError(f"Adaptador não registrado para '{src}' -> '{dst}'.")

        base_meta = {"source_format": src, "target_format": dst, "project_id": proj, "correlation_id": corr}
        key_pii_flag = [False]
        try:
            bounded_input: dict[str, Any] = _clone_bounded(
                payload,
                max_depth=self.max_depth,
                sanitizer=self.sanitizer,
                _key_pii_flag=key_pii_flag,
            )
        except (ValueError, TypeError) as exc:
            return await self._finalize(
                AdaptationReport(
                    **base_meta,
                    pii_redacted=key_pii_flag[0],
                    blocked=True,
                    block_reasons=[_neutralize_reason(str(exc), self.sanitizer)],
                ),
                spec=spec,
                bus=bus,
            )

        # Gate 1: Blindagem Heimdall ANTES da transformação
        pre = self.sanitizer.sanitize_payload(bounded_input)
        pii_redacted = bool(key_pii_flag[0] or pre.pii_findings or pre.redacted_fields or pre.secrets_redacted)
        pre_reasons = [_neutralize_reason(r, self.sanitizer) for r in pre.block_reasons]
        if pre.blocked and strict_security:
            return await self._finalize(
                AdaptationReport(**base_meta, pii_redacted=pii_redacted, blocked=True, block_reasons=pre_reasons),
                spec=spec,
                bus=bus,
            )

        working_input = pre.sanitized_data if isinstance(pre.sanitized_data, dict) else {}
        transformed: dict[str, Any] = {}
        for static_path, static_val in spec.static_fields.items():
            _set_by_path(transformed, static_path, copy.deepcopy(static_val))

        mapped_fields = 0
        consumed: set[str] = set()
        for rule in spec.rules:
            found, raw_val = _get_by_path(working_input, rule.source_path)
            if found and raw_val is not None:
                _set_by_path(transformed, rule.target_path, _apply_coercion(copy.deepcopy(raw_val), rule.coercion))
                mapped_fields += 1
                consumed.add(rule.source_path)
            elif rule.default is not None:
                _set_by_path(transformed, rule.target_path, _apply_coercion(copy.deepcopy(rule.default), rule.coercion))
                mapped_fields += 1
            elif rule.required:
                raise ValueError(f"Campo obrigatório ausente no payload: '{rule.source_path}'.")

        unmapped = [leaf for leaf in _collect_leaf_paths(working_input) if not any(leaf == c or leaf.startswith(f"{c}.") for c in consumed)]

        # Gate 2: Blindagem Heimdall DEPOIS da transformação
        post = self.sanitizer.sanitize_payload(transformed)
        pii_redacted = bool(pii_redacted or post.pii_findings or post.redacted_fields or post.secrets_redacted)
        post_reasons = [_neutralize_reason(r, self.sanitizer) for r in post.block_reasons]
        reasons = list(dict.fromkeys(pre_reasons + post_reasons))
        if post.blocked and strict_security:
            return await self._finalize(
                AdaptationReport(**base_meta, pii_redacted=pii_redacted, blocked=True, block_reasons=reasons),
                spec=spec,
                bus=bus,
            )

        final_payload = post.sanitized_data if isinstance(post.sanitized_data, dict) else {}
        report = AdaptationReport(
            **base_meta,
            transformed_payload=final_payload,
            mapped_fields=mapped_fields,
            unmapped_fields=unmapped,
            pii_redacted=pii_redacted,
            blocked=False,
            block_reasons=reasons,
        )
        return await self._finalize(report, spec=spec, bus=bus)

    async def _finalize(self, report: AdaptationReport, *, spec: ContractAdapterSpec, bus: MercurioEventBus | None) -> AdaptationReport:
        """Publica telemetria segura no Mercúrio (sem vazar payload bloqueado) e arquiva cópia."""
        published = False
        if bus is not None:
            priority: EventPriority = "high" if (report.blocked or report.block_reasons) else "normal"
            event_payload: dict[str, Any] = {
                "source_format": report.source_format,
                "target_format": report.target_format,
                "mapped_fields": report.mapped_fields,
                "unmapped_fields": list(report.unmapped_fields),
                "pii_redacted": report.pii_redacted,
                "blocked": report.blocked,
                "block_reasons": [_neutralize_reason(r, self.sanitizer) for r in report.block_reasons],
            }
            if not report.blocked and not report.block_reasons:
                event_payload["transformed_payload"] = copy.deepcopy(report.transformed_payload)

            event = PantheonEvent(
                correlation_id=report.correlation_id,
                source=PROTEU_SOURCE,
                topic=PROTEU_ADAPTED_TOPIC,
                priority=priority,
                project_id=report.project_id,
                payload=event_payload,
                metadata={"adapter_name": spec.name, "adapter_version": spec.version},
            )
            result = await bus.publish(event)
            published = bool(result.accepted and not result.blocked)

        final_report = report.model_copy(update={"event_published": published}, deep=True)
        self._history.append(final_report.model_copy(deep=True))
        return final_report.model_copy(deep=True)
