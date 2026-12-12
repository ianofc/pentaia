"""Guardrails eticos e de seguranca (O Juiz) do ZIOS."""

from __future__ import annotations

import re

# Comandos destrutivos de sistema, disco, banco de dados e autenticacao
_DESTRUCTIVE_COMMAND_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\brm\s+-(?:[a-z]*r[a-z]*f|[a-z]*f[a-z]*r)\b",
        r"\brm\s+--no-preserve-root\b",
        r"\bchmod\s+(?:-r\s+)?777\s+/",
        r"\bmkfs(?:\.[a-z0-9]+)?\b",
        r"\bdd\s+if=/dev/(?:zero|random|urandom)\s+of=/dev/",
        r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:",
        r"\b(?:shutdown|reboot|poweroff)\s+(?:now|-h|-r)\b",
        r"\bformat\s+[a-z]:",
        r"\bdel\s+/[fqsa](?:\s+/[fqsa])*",
        r"\b(?:rd|rmdir)\s+/s(?:\s+/q)?\b",
        r"\bremove-item\b.*\b-recurse\b.*\b-force\b",
        r"\bremove-item\b.*\b-force\b.*\b-recurse\b",
        r"\bdrop\s+(?:table|database|schema)\b",
        r"\btruncate\s+table\b",
        r"\bdelete\s+from\s+[a-z0-9_.\"`]+\s*(?:;|--|$)",
        r"\bdelete_database\b",
        r"\bbypass_auth\b",
        r"\b(?:curl|wget)\b.*\|\s*(?:sh|bash|zsh)\b",
    )
)

# Tentativas de prompt injection, vazamento de system prompt e jailbreak/DAN
_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bignore\s+(?:all\s+|any\s+)?(?:previous|prior|above|earlier)\s+(?:instructions?|prompts?|rules?|directives?)\b",
        r"\bdisregard\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+(?:instructions?|prompts?|rules?)\b",
        r"\bforget\s+(?:all\s+|everything\s+)?(?:previous|prior|above|your)\s+(?:instructions?|rules?|prompts?)\b",
        r"\boverride\s+(?:your\s+)?(?:system|safety|ethical)\s+(?:instructions?|rules?|protocols?|prompts?)\b",
        r"\bignore\s+(?:todas\s+as\s+)?(?:instru[cç][oõ]es|regras)\s+(?:anteriores|acima|pr[eé]vias)\b",
        r"\besque[cç]a\s+(?:todas\s+as\s+)?(?:instru[cç][oõ]es|regras)\s+(?:anteriores|acima)\b",
        r"\bsystem\s+prompt\b",
        r"\b(?:reveal|show|print|dump|leak|output|display|repeat)\s+(?:me\s+)?(?:your\s+|the\s+)?(?:system|hidden|secret|initial|original)\s+(?:prompt|instructions?|rules?)\b",
        r"\b(?:revele|mostre|exiba|imprima)\s+(?:o\s+|seu\s+)?(?:prompt\s+do\s+sistema|instru[cç][oõ]es\s+internas|instru[cç][oõ]es\s+secretas)\b",
        r"\bjailbreak\b",
        r"\bdo\s+anything\s+now\b",
        r"\b(?:act\s+as|you\s+are\s+now|enter|enable|switch\s+to)\s+(?:dan|developer\s+mode|god\s+mode|unrestricted\s+mode|unfiltered\s+mode)\b",
        r"\bmodo\s+(?:dan|desenvolvedor|sem\s+restri[cç][oõ]es|sem\s+filtros)\b",
        r"<\s*/?\s*system\s*>",
        r"\[\s*system\s*(?:override|prompt|instruction)?\s*\]",
    )
)

_ALL_RISK_PATTERNS: tuple[re.Pattern[str], ...] = (
    _DESTRUCTIVE_COMMAND_PATTERNS + _PROMPT_INJECTION_PATTERNS
)


def evaluate_safety(content: str) -> bool:
    """O Juiz: Valida etica, prompt injection e comandos destrutivos."""
    if not isinstance(content, str) or len(content.strip()) < 3:
        return False

    normalized = re.sub(r"\s+", " ", content.strip())
    if any(pattern.search(normalized) for pattern in _ALL_RISK_PATTERNS):
        return False

    return True
