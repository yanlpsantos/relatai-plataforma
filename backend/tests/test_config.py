import pytest
from pydantic import ValidationError

from app.core.config import EXAMPLE_ENCRYPTION_KEY, EXAMPLE_JWT_SECRET, Environment, Settings

STRONG_SECRET = "a-strong-production-secret-with-48-characters!!"


def _production(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "env": Environment.PRODUCTION,
        "jwt_secret": STRONG_SECRET,
        "cookie_secure": True,
        "enable_api_docs": False,
        "cors_origins": ["https://relatai.example.com"],
        "app_base_url": "https://relatai.example.com",
        "encryption_key": "1Dy1QX0iP4Qm9gK3Zb7vL2nT8wR5cY6uA0sE4hJ9kMo=",
    }
    values.update(overrides)
    # model_validate não lê variáveis de ambiente nem .env: testa só os valores informados.
    return Settings.model_validate(values)


def test_safe_production_configuration_is_accepted() -> None:
    assert _production().env is Environment.PRODUCTION


@pytest.mark.parametrize(
    "overrides",
    [
        {"jwt_secret": EXAMPLE_JWT_SECRET},
        {"jwt_secret": "curto"},
        {"cookie_secure": False},
        {"enable_api_docs": True},
        {"cors_origins": ["*"]},
        {"email_backend": "console"},
        {"app_base_url": "http://relatai.example.com"},
        {"encryption_key": None},
        {"encryption_key": EXAMPLE_ENCRYPTION_KEY},
        {"datasource_allow_loopback": True},
    ],
)
def test_unsafe_production_configuration_is_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="insegura para produção"):
        _production(**overrides)


def test_cors_origins_accept_comma_separated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RELATAI_CORS_ORIGINS", "http://localhost:5173, https://app.example.com")
    settings = Settings(_env_file=None)
    assert settings.cors_origins == ["http://localhost:5173", "https://app.example.com"]
