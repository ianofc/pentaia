"""Ponte segura entre a PentaIA (Runtime) e o AI Agent CLI (Build-Time).

Fronteira oficial (ver ECOSYSTEM_ARCHITECTURE.md):
- A PentaIA (ZIOS) aprende com o usuario em runtime e decide O QUE evoluir.
- O AI Agent CLI (penta-spec-cli) audita, testa e valida o codigo gerado
  (Heimdall Zero-Trust v2) ANTES de qualquer execucao ou promocao.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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


class ZiosSelfCoder:
    """Delega a auditoria e evolucao segura de scripts da PentaIA ao AI Agent CLI."""

    def __init__(self, sandbox_path: str = "sandbox/runtime"):
        self.sandbox_root = Path(sandbox_path).resolve()
        self.sandbox_root.mkdir(parents=True, exist_ok=True)
        self.evolutions_dir = self.sandbox_root / "evolutions"
        self.evolutions_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.evolutions_dir / "registry.json"

    def audit_script(self, rel_file: str) -> dict[str, Any]:
        """Executa auditoria estatica Zero-Trust via penta-spec-cli (Heimdall v2)."""
        core = _load_penta_spec_core()
        if core is None:
            return {
                "passed": False,
                "engine": "unavailable",
                "violations": [
                    {
                        "severity": "CRITICAL",
                        "file": rel_file,
                        "rule_violated": "AI Agent CLI ausente",
                        "detail": "Instale penta-spec-cli (pip install -e .) antes de executar scripts gerados.",
                    }
                ],
            }

        violations = core.run_static_checks(self.sandbox_root, [rel_file])
        has_blocking = any(
            v.severity.upper() == "CRITICAL" or "Heimdall" in v.rule_violated
            for v in violations
        )
        return {
            "passed": not has_blocking,
            "engine": "penta-spec-cli:heimdall-v2",
            "violations_count": len(violations),
            "violations": [v.model_dump() for v in violations],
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
        timeout_seconds: int = 10,
    ) -> dict[str, Any]:
        """Audita obrigatoriamente via penta-spec-cli antes de executar com timeout isolado."""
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

        proc = subprocess.run(
            [sys.executable, proposal["file"]],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return {
            "executed": True,
            "blocked": False,
            "status": "executed_in_sandbox" if proc.returncode == 0 else "runtime_error",
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "proposal": proposal,
        }
