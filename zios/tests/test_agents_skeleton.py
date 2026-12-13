"""Testes determinísticos ATENA para `agents_skeleton`."""

from __future__ import annotations

import pytest

from agents_skeleton import (
    BuildTimeOperatorProtocol,
    HeimdallAgentProtocol,
    MercurioAgentProtocol,
    get_agent,
    get_agent_catalog,
    list_agents,
    list_pending_functions,
    render_summary,
    validate_real_paths,
)
from heimdall import HeimdallSanitizer
from mercurio.bus import MercurioEventBus
from zios.core.coding import ZiosSelfCoder


def test_ecosystem_skeleton_registers_all_8_agents_plus_build_time() -> None:
    catalog = get_agent_catalog()
    expected = {
        "iris",
        "heimdall",
        "mercurio",
        "tas",
        "zios",
        "atena",
        "mnemos",
        "chronos",
        "clio",
        "atlas",
        "temis",
        "orfeu",
        "demeter",
        "hipnos",
        "perseu",
        "argos",
        "thor",
        "prometeu",
        "loki",
        "odisseu",
        "ariadne",
        "apolo",
        "proteu",
        "delfos",
        "fenix",
        "build_time_cli",
    }
    assert set(catalog.keys()) == expected
    assert len(list_agents("runtime_pillar")) == 5
    assert len(list_agents("cross_cutting")) == 20
    assert len(list_agents("build_time")) == 1

    summary = render_summary()
    assert summary["agents_total"] == 26
    assert summary["functions_implemented"] > 0
    assert summary["functions_pending"] == len(list_pending_functions()) == 0

    with pytest.raises(KeyError):
        get_agent("inexistente")


def test_all_implemented_paths_exist_in_repository() -> None:
    missing = validate_real_paths()
    assert missing == [], f"Arquivos ausentes no esqueleto: {missing}"


def test_concrete_implementations_match_agent_protocols(tmp_path) -> None:
    assert isinstance(HeimdallSanitizer(), HeimdallAgentProtocol)
    assert isinstance(MercurioEventBus(), MercurioAgentProtocol)
    assert isinstance(ZiosSelfCoder(sandbox_path=str(tmp_path)), BuildTimeOperatorProtocol)
