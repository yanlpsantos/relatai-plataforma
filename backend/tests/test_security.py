import uuid

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.logging import REDACTED, configure_logging, get_logger, redact_sensitive
from app.core.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    validate_password_strength,
    verify_password,
)


def test_password_hash_roundtrip() -> None:
    hashed = hash_password("uma-senha-bem-longa")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "uma-senha-bem-longa")
    assert not verify_password(hashed, "outra-senha-qualquer")
    assert not verify_password("hash-corrompido", "uma-senha-bem-longa")


@pytest.mark.parametrize(
    "password",
    [
        "curta",
        "  com-espacos-nas-pontas  ",
        "aaaaaaaaaaaaaaaa",
        "x" * 129,
        "joana.souza-2026!",  # contém o e-mail
    ],
)
def test_weak_passwords_rejected(password: str) -> None:
    with pytest.raises(ValueError):
        validate_password_strength(password, email="joana.souza@example.com")


def test_reasonable_passphrase_accepted() -> None:
    validate_password_strength("cavalo correto bateria grampo", email="joana.souza@example.com")


def test_access_token_roundtrip(settings: Settings) -> None:
    user_id, org_id = uuid.uuid4(), uuid.uuid4()
    token, expires_in = create_access_token(settings, user_id=user_id, organization_id=org_id)
    claims = decode_access_token(settings, token)
    assert (claims.user_id, claims.organization_id) == (user_id, org_id)
    assert expires_in == settings.access_token_ttl_minutes * 60


def test_access_token_with_other_secret_rejected(settings: Settings) -> None:
    token, _ = create_access_token(settings, user_id=uuid.uuid4(), organization_id=uuid.uuid4())
    other = settings.model_copy(update={"jwt_secret": SecretStr("x" * 40)})
    with pytest.raises(InvalidTokenError):
        decode_access_token(other, token)


def test_refresh_tokens_are_random_and_hashed() -> None:
    a, b = generate_opaque_token(), generate_opaque_token()
    assert a != b
    assert len(a) >= 43  # 256 bits em base64url
    assert hash_opaque_token(a) != a
    assert len(hash_opaque_token(a)) == 64


def test_log_redaction_covers_nested_structures() -> None:
    event = {
        "event": "datasource_test",
        "password": "segredo",
        "Authorization": "Bearer abc",
        "details": {"api_key": "sk-123", "host": "db.interno", "items": [{"token": "t"}]},
    }
    result = redact_sensitive(None, "info", event)
    assert result["password"] == REDACTED
    assert result["Authorization"] == REDACTED
    assert result["details"]["api_key"] == REDACTED
    assert result["details"]["host"] == "db.interno"
    assert result["details"]["items"][0]["token"] == REDACTED


def test_module_level_loggers_follow_later_configuration(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Loggers de módulo são criados na importação, antes de configure_logging.
    logger = get_logger("access")
    configure_logging("INFO", "json")
    logger.info("probe", password="nao-pode-vazar")
    output = capsys.readouterr().out
    assert '"log_type": "access"' in output
    assert "nao-pode-vazar" not in output
