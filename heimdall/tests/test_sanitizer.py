"""Testes determinísticos ATENA para `heimdall.sanitizer`."""

from __future__ import annotations

from heimdall import (
    HeimdallSanitizer,
    HeimdallSanitizerProtocol,
    sanitize_payload,
    sanitize_text,
    validate_crud_operation,
)


def test_sanitizer_implements_protocol_and_redacts_lgpd_pii_in_text() -> None:
    sanitizer = HeimdallSanitizer()
    assert isinstance(sanitizer, HeimdallSanitizerProtocol)

    raw = (
        "Contato: Maria (CPF 123.456.789-01, CNPJ 12.345.678/0001-99), "
        "email maria.silva@iosantos.com.br, tel (11) 98765-4321."
    )
    cleaned, findings = sanitize_text(raw)

    assert "123.456.789-01" not in cleaned
    assert "12.345.678/0001-99" not in cleaned
    assert "maria.silva@iosantos.com.br" not in cleaned
    assert "98765-4321" not in cleaned
    assert "[REDACTED_CPF]" in cleaned
    assert "[REDACTED_CNPJ]" in cleaned
    assert "[REDACTED_EMAIL]" in cleaned
    assert "[REDACTED_PHONE]" in cleaned
    assert {"cpf", "cnpj", "email", "phone_br"}.issubset(set(findings))


def test_sanitizer_redacts_nested_sensitive_fields_and_synthetic_tokens() -> None:
    synthetic_bearer = "Bearer " + ("abcDEF123456" * 2)
    synthetic_jwt = "eyJhbGciOiJIUzI1NiJ9." + ("payload12345") + "." + ("sig123456789")
    synthetic_key = "sk-" + ("A1b2C3d4E5" * 3)

    report = sanitize_payload(
        {
            "user": {
                "name": "Ian",
                "password": "super-secret-value",
                "notes": f"Auth={synthetic_bearer} jwt={synthetic_jwt} key={synthetic_key}",
            },
            "meta": {"safe_count": 42},
        }
    )

    assert report.blocked is False
    assert report.sanitized_data["user"]["name"] == "Ian"
    assert report.sanitized_data["user"]["password"] == "***"
    assert synthetic_bearer not in report.sanitized_data["user"]["notes"]
    assert synthetic_jwt not in report.sanitized_data["user"]["notes"]
    assert synthetic_key not in report.sanitized_data["user"]["notes"]
    assert "user.password" in report.redacted_fields
    assert "user.notes" in report.redacted_fields
    assert report.secrets_redacted >= 4


def test_crud_validation_enforces_rbac_filters_and_blocks_injections() -> None:
    # Viewer não pode criar ou deletar
    denied_viewer = validate_crud_operation(
        "CREATE",
        "students",
        {"name": "Aluno Teste"},
        actor_role="viewer",
    )
    assert denied_viewer.allowed is False
    assert any("rbac_denied" in reason for reason in denied_viewer.reasons)

    # Admin tentando DELETE sem opt-in destrutivo e sem filtro explícito
    unsafe_delete = validate_crud_operation(
        "DELETE",
        "students",
        {},
        actor_role="admin",
        allow_destructive=False,
    )
    assert unsafe_delete.allowed is False
    assert "destructive_operation_requires_explicit_opt_in" in unsafe_delete.reasons
    assert "unsafe_delete_without_explicit_filter" in unsafe_delete.reasons

    # Admin com opt-in e filtro explícito passa
    safe_delete = validate_crud_operation(
        "DELETE",
        "students",
        {"id": "stu-001"},
        actor_role="admin",
        allow_destructive=True,
    )
    assert safe_delete.allowed is True

    # SQLi, NoSQLi e path traversal bloqueados
    sqli = validate_crud_operation(
        "READ",
        "students",
        {"query": "'; DROP TABLE students; --"},
        actor_role="viewer",
    )
    assert sqli.allowed is False
    assert any("sql_injection" in reason for reason in sqli.reasons)

    nosqli = validate_crud_operation(
        "READ",
        "students",
        {"filters": {"$where": "this.active == true"}},
        actor_role="viewer",
    )
    assert nosqli.allowed is False
    assert any("nosql_injection_operator" in reason for reason in nosqli.reasons)

    traversal = validate_crud_operation(
        "UPDATE",
        "../etc/passwd",
        {"file": "../../secrets.env"},
        actor_role="editor",
    )
    assert traversal.allowed is False
    assert any("path_traversal" in reason for reason in traversal.reasons)
