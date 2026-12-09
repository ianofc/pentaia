from __future__ import annotations

import sys
from pathlib import Path

PENTAIA_ROOT = Path(__file__).resolve().parents[2]
if str(PENTAIA_ROOT) not in sys.path:
    sys.path.insert(0, str(PENTAIA_ROOT))

from zios.core.coding import ZiosSelfCoder


def test_zios_self_coder_blocks_unsafe_eval_via_penta_spec_cli(tmp_path: Path):
    coder = ZiosSelfCoder(sandbox_path=str(tmp_path / "sandbox"))
    result = coder.run_tool(
        code="def danger(x):\n    return eval(x)\nprint(danger('1+1'))\n",
        tool_name="unsafe_script.py",
        goal="Script inseguro que deve ser barrado pelo Heimdall",
    )
    assert result["blocked"] is True
    assert result["executed"] is False
    assert result["status"] == "blocked_by_heimdall"
    assert result["proposal"]["audit"]["engine"] == "penta-spec-cli:heimdall-v2"
    assert result["proposal"]["audit"]["violations_count"] >= 1


def test_zios_self_coder_approves_and_runs_clean_script_with_audit_trail(tmp_path: Path):
    coder = ZiosSelfCoder(sandbox_path=str(tmp_path / "sandbox"))
    result = coder.run_tool(
        code="def sum_scores(a: int, b: int) -> int:\n    return a + b\nprint(sum_scores(4, 6))\n",
        tool_name="clean_helper.py",
        goal="Helper deterministico de soma",
    )
    assert result["blocked"] is False
    assert result["executed"] is True
    assert result["returncode"] == 0
    assert result["stdout"].strip() == "10"

    evolutions = coder.list_evolutions()
    assert len(evolutions) == 1
    assert evolutions[0]["status"] == "approved_for_sandbox"
    assert evolutions[0]["tool_name"] == "clean_helper.py"
