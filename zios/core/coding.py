"""Ponte segura entre a PentaIA (Runtime) e o AI Agent CLI (Build-Time).

Fronteira oficial (ver ECOSYSTEM_ARCHITECTURE.md):
- A PentaIA (ZIOS) aprende com o usuario em runtime e decide O QUE evoluir.
- O AI Agent CLI (penta-spec-cli) audita, testa e valida o codigo gerado
  (Heimdall Zero-Trust v2) ANTES de qualquer execucao ou promocao.
- Defesa em profundidade: auditoria AST local bloqueia imports perigosos
  (os, subprocess, shutil, socket, ctypes, importlib) e chamadas dinamicas
  (eval, exec, __import__, compile), timeout obrigatorio com teto seguro e
  controle de politica via variavel de ambiente ZIOS_ALLOW_SELF_CODER
  (opt-out explicito com ZIOS_ALLOW_SELF_CODER=false; quando ausente, mantem
  compatibilidade com zios/tests/test_self_coder.py sempre exigindo auditoria
  Heimdall v2 + AST).
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

DEFAULT_TIMEOUT_SECONDS = 5
MAX_TIMEOUT_SECONDS = 15

BLOCKED_IMPORTS = frozenset(
    {
        "os",
        "subprocess",
        "shutil",
        "socket",
        "ctypes",
        "importlib",
    }
)

BLOCKED_CALLS = frozenset(
    {
        "eval",
        "exec",
        "__import__",
        "compile",
    }
)

BLOCKED_GETATTR_TARGETS = frozenset(
    {
        "eval",
        "exec",
        "__import__",
        "compile",
        "system",
        "popen",
    }
)


def _load_penta_spec_core():
    """Carrega o motor penta-spec-cli instalado globalmente (ou workspace oficial)."""
    try:
        import spec_scanner as core  # type: ignore

        return core
    except ImportError:
        cli_workspace = Path(
            os.getenv("PENTA_SPEC_CLI_DIR", r"C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli")
        )
        if cli_workspace.is_dir() and str(cli_workspace) not in sys.path:
            sys.path.insert(0, str(cli_workspace))
            import spec_scanner as core  # type: ignore

            return core
        return None


def _sanitize_tool_name(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_.-]+", "_", name.strip())
    if not clean.endswith(".py"):
        clean = f"{clean}.py"
    clean = Path(clean).name
    if not clean or clean in {".py", "..py"}:
        return "generated_tool.py"
    return clean


def _is_self_coder_enabled_by_env() -> bool:
    """Verifica a trava ZIOS_ALLOW_SELF_CODER.

    Quando nao definida, permanece habilitada apenas para scripts aprovados pela
    auditoria Heimdall v2 + AST (compatibilidade com zios/tests/test_self_coder.py).
    Defina ZIOS_ALLOW_SELF_CODER=false (ou 0/no/off) para bloquear toda execucao.
    """
    raw = os.getenv("ZIOS_ALLOW_SELF_CODER")
    if raw is None or not raw.strip():
        return True
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _ast_security_audit(file_path: Path, rel_file: str) -> list[dict[str, Any]]:
    """Auditoria AST local (defesa em profundidade) contra imports e chamadas perigosas."""
    violations: list[dict[str, Any]] = []
    if not file_path.is_file():
        return [
            {
                "severity": "CRITICAL",
                "file": rel_file,
                "rule_violated": "Heimdall AST Sandbox: arquivo ausente",
                "detail": f"Script '{rel_file}' nao encontrado no sandbox.",
            }
        ]

    try:
        source = file_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel_file)
    except SyntaxError as exc:
        return [
            {
                "severity": "CRITICAL",
                "file": rel_file,
                "line": exc.lineno or 1,
                "rule_violated": "Heimdall AST Sandbox: SyntaxError",
                "detail": f"Codigo Python invalido: {exc.msg}",
            }
        ]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_module = alias.name.split(".")[0]
                if root_module in BLOCKED_IMPORTS:
                    violations.append(
                        {
                            "severity": "CRITICAL",
                            "file": rel_file,
                            "line": getattr(node, "lineno", 1),
                            "rule_violated": "Heimdall AST Sandbox: import proibido",
                            "detail": f"Import perigoso bloqueado no sandbox: '{alias.name}'.",
                        }
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root_module = node.module.split(".")[0]
                if root_module in BLOCKED_IMPORTS:
                    violations.append(
                        {
                            "severity": "CRITICAL",
                            "file": rel_file,
                            "line": getattr(node, "lineno", 1),
                            "rule_violated": "Heimdall AST Sandbox: import proibido",
                            "detail": f"Import perigoso bloqueado no sandbox: 'from {node.module} import ...'.",
                        }
                    )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
                if func_name in BLOCKED_CALLS:
                    violations.append(
                        {
                            "severity": "CRITICAL",
                            "file": rel_file,
                            "line": getattr(node, "lineno", 1),
                            "rule_violated": "Heimdall AST Sandbox: chamada proibida",
                            "detail": f"Chamada perigosa bloqueada no sandbox: '{func_name}()'.",
                        }
                    )
                elif func_name == "getattr" and len(node.args) >= 2:
                    attr_arg = node.args[1]
                    if (
                        isinstance(attr_arg, ast.Constant)
                        and isinstance(attr_arg.value, str)
                        and attr_arg.value in BLOCKED_GETATTR_TARGETS
                    ):
                        violations.append(
                            {
                                "severity": "CRITICAL",
                                "file": rel_file,
                                "line": getattr(node, "lineno", 1),
                                "rule_violated": "Heimdall AST Sandbox: acesso dinamico proibido",
                                "detail": f"Acesso dinamico perigoso bloqueado via getattr: '{attr_arg.value}'.",
                            }
                        )
            elif isinstance(node.func, ast.Attribute):
                if node.func.attr in BLOCKED_CALLS:
                    violations.append(
                        {
                            "severity": "CRITICAL",
                            "file": rel_file,
                            "line": getattr(node, "lineno", 1),
                            "rule_violated": "Heimdall AST Sandbox: chamada proibida",
                            "detail": f"Chamada perigosa bloqueada no sandbox: '.{node.func.attr}()'.",
                        }
                    )

    return violations


def _decode_stream(stream: Optional[Union[str, bytes]]) -> str:
    if stream is None:
        return ""
    if isinstance(stream, bytes):
        return stream.decode("utf-8", errors="replace")
    return stream


class ZiosSelfCoder:
    """Delega a auditoria e evolucao segura de scripts da PentaIA ao AI Agent CLI."""

    def __init__(
        self,
        sandbox_path: str = "sandbox/runtime",
        allow_execution: Optional[bool] = None,
    ):
        self.sandbox_root = Path(sandbox_path).resolve()
        self.sandbox_root.mkdir(parents=True, exist_ok=True)
        self.evolutions_dir = self.sandbox_root / "evolutions"
        self.evolutions_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.evolutions_dir / "registry.json"
        self._allow_execution_override = allow_execution

    def _is_execution_allowed(self) -> bool:
        if self._allow_execution_override is not None:
            return bool(self._allow_execution_override)
        return _is_self_coder_enabled_by_env()

    def audit_script(self, rel_file: str) -> dict[str, Any]:
        """Executa auditoria estatica Zero-Trust via penta-spec-cli (Heimdall v2) + AST."""
        file_path = (self.sandbox_root / rel_file).resolve()
        try:
            file_path.relative_to(self.sandbox_root)
        except ValueError:
            return {
                "passed": False,
                "engine": "heimdall-ast-sandbox",
                "violations_count": 1,
                "violations": [
                    {
                        "severity": "CRITICAL",
                        "file": rel_file,
                        "rule_violated": "Heimdall AST Sandbox: path traversal",
                        "detail": "Caminho fora do diretorio sandbox nao e permitido.",
                    }
                ],
            }

        ast_violations = _ast_security_audit(file_path, rel_file)

        core = _load_penta_spec_core()
        if core is None:
            violations = [
                {
                    "severity": "CRITICAL",
                    "file": rel_file,
                    "rule_violated": "AI Agent CLI ausente",
                    "detail": "Instale penta-spec-cli (pip install -e .) antes de executar scripts gerados.",
                },
                *ast_violations,
            ]
            return {
                "passed": False,
                "engine": "unavailable",
                "violations_count": len(violations),
                "violations": violations,
            }

        cli_violations = core.run_static_checks(self.sandbox_root, [rel_file])
        combined_violations: list[dict[str, Any]] = [
            v.model_dump() for v in cli_violations
        ] + ast_violations

        has_blocking = any(
            str(v.get("severity", "")).upper() == "CRITICAL"
            or "Heimdall" in str(v.get("rule_violated", ""))
            for v in combined_violations
        )
        return {
            "passed": not has_blocking,
            "engine": "penta-spec-cli:heimdall-v2",
            "violations_count": len(combined_violations),
            "violations": combined_violations,
        }

    def _append_registry(self, entry: dict[str, Any]) -> None:
        items: list[dict[str, Any]] = []
        if self.registry_path.exists():
            try:
                items = json.loads(self.registry_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                items = []
        items.insert(0, entry)
        self.registry_path.write_text(
            json.dumps(items[:100], indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def propose_evolution(
        self,
        goal: str,
        code: str,
        tool_name: str = "generated_tool.py",
    ) -> dict[str, Any]:
        """Grava uma proposta de script em sandbox, audita via penta-spec-cli e registra na fila."""
        safe_name = _sanitize_tool_name(tool_name)
        rel_path = f"evolutions/{safe_name}"
        file_path = self.sandbox_root / rel_path
        file_path.write_text(code, encoding="utf-8")

        audit = self.audit_script(rel_path)
        status = "approved_for_sandbox" if audit["passed"] else "blocked_by_heimdall"
        record = {
            "id": f"evo-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}",
            "goal": goal,
            "tool_name": safe_name,
            "file": str(file_path),
            "status": status,
            "audit": audit,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._append_registry(record)
        return record

    def list_evolutions(self) -> list[dict[str, Any]]:
        if not self.registry_path.exists():
            return []
        try:
            return json.loads(self.registry_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []

    def run_tool(
        self,
        code: str,
        tool_name: str = "generated_tool.py",
        goal: str = "Runtime self-coding tool",
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """Audita obrigatoriamente via penta-spec-cli + AST antes de executar com timeout isolado."""
        proposal = self.propose_evolution(goal=goal, code=code, tool_name=tool_name)
        if not proposal["audit"]["passed"]:
            return {
                "executed": False,
                "blocked": True,
                "status": "blocked_by_heimdall",
                "proposal": proposal,
                "stdout": "",
                "stderr": "Execucao bloqueada pelo Heimdall (penta-spec-cli): violacao CRITICAL detectada.",
            }

        if not self._is_execution_allowed():
            return {
                "executed": False,
                "blocked": True,
                "status": "disabled_by_policy",
                "proposal": proposal,
                "stdout": "",
                "stderr": (
                    "Execucao bloqueada pela politica ZIOS_ALLOW_SELF_CODER=false. "
                    "Defina ZIOS_ALLOW_SELF_CODER=true para habilitar a execucao em sandbox."
                ),
            }

        try:
            requested_timeout = int(timeout_seconds)
        except (TypeError, ValueError):
            requested_timeout = DEFAULT_TIMEOUT_SECONDS
        effective_timeout = max(1, min(requested_timeout, MAX_TIMEOUT_SECONDS))

        try:
            proc = subprocess.run(
                [sys.executable, proposal["file"]],
                cwd=str(self.sandbox_root),
                capture_output=True,
                text=True,
                timeout=effective_timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            return {
                "executed": False,
                "blocked": False,
                "timed_out": True,
                "status": "timeout_exceeded",
                "returncode": -1,
                "stdout": _decode_stream(exc.stdout),
                "stderr": (
                    f"Execucao interrompida: limite de timeout ({effective_timeout}s) excedido."
                ),
                "proposal": proposal,
            }

        return {
            "executed": True,
            "blocked": False,
            "status": "executed_in_sandbox" if proc.returncode == 0 else "runtime_error",
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "proposal": proposal,
        }
