import ipaddress
from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Valores usados apenas em .env.example; o boot em produção é recusado se forem mantidos.
EXAMPLE_JWT_SECRET = "change-me-dev-only-secret-at-least-32-chars"  # noqa: S105
EXAMPLE_ENCRYPTION_KEY = "Y2hhdmUtZGUtZXhlbXBsby1zby1wYXJhLWRldi0zMmI="


class EmailBackend(StrEnum):
    SMTP = "smtp"
    # Só desenvolvimento: escreve o e-mail no log (inclusive links com token).
    CONSOLE = "console"
    # Só testes: guarda as mensagens em memória.
    MEMORY = "memory"


class AIProviderKind(StrEnum):
    """Quem responde ao Copilot (ver docs/AI_ARCHITECTURE.md)."""

    # Sem IA: o Copilot fica indisponível e o resto do sistema segue normal.
    NONE = "none"
    # Google Gemini, pelo formato compatível com a OpenAI.
    GEMINI = "gemini"
    # Qualquer servidor no formato da OpenAI (OpenAI, Ollama, vLLM, OpenRouter…): exige base_url.
    OPENAI_COMPATIBLE = "openai_compatible"


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RELATAI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Environment = Environment.DEVELOPMENT
    app_name: str = "RelatAI"

    database_url: str = "postgresql+asyncpg://relatai:relatai@localhost:5432/relatai"
    # Papel com que a aplicação trabalha (`SET ROLE` ao conectar): sem posse das tabelas e sem
    # BYPASSRLS, sujeito ao isolamento entre organizações (migração 0022). Vazio: o usuário da
    # URL, como está (ex.: em produção, um usuário de login que já é `relatai_app`).
    database_role: str | None = Field(default="relatai_app", pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    # Migrações rodam com o dono das tabelas; sem esta, usam `database_url`.
    migration_database_url: str | None = None
    database_pool_size: int = Field(default=10, ge=1, le=100)
    database_echo: bool = False

    jwt_secret: SecretStr = SecretStr(EXAMPLE_JWT_SECRET)
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    jwt_issuer: str = "relatai"
    jwt_audience: str = "relatai-api"
    access_token_ttl_minutes: int = Field(default=15, ge=1, le=60)
    refresh_token_ttl_days: int = Field(default=7, ge=1, le=90)
    # Janela em que reapresentar um refresh token recém-rotacionado não é tratado como roubo
    # (várias abas renovando a sessão ao mesmo tempo).
    refresh_reuse_grace_seconds: int = Field(default=30, ge=0, le=300)

    cookie_secure: bool = False
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    login_max_attempts: int = Field(default=5, ge=1, le=50)
    login_lockout_minutes: int = Field(default=15, ge=1, le=1440)

    # URL pública do frontend, usada nos links enviados por e-mail.
    app_base_url: str = "http://localhost:5173"
    # Cadastro público (cria uma nova organização). Instalações on-premises costumam desligar.
    signup_enabled: bool = True
    email_verification_ttl_hours: int = Field(default=48, ge=1, le=168)
    password_reset_ttl_minutes: int = Field(default=60, ge=5, le=1440)
    invitation_ttl_days: int = Field(default=7, ge=1, le=30)
    # Robô de trabalhos em segundo plano: quantos ao mesmo tempo, de quanto em quanto
    # tempo procura trabalho novo e o tempo máximo de cada um.
    worker_concurrency: int = Field(default=2, ge=1, le=16)
    worker_poll_seconds: float = Field(default=2.0, ge=0.2, le=60)
    job_timeout_seconds: int = Field(default=900, ge=30, le=3600)
    # Maior soma de anexos num e-mail agendado (muitos servidores recusam acima de 20–25 MB).
    email_max_attachment_mb: int = Field(default=15, ge=1, le=50)
    # Maior corpo de requisição aceito (413 acima disso): protege a memória do servidor.
    max_request_bytes: int = Field(default=8 * 1024 * 1024, ge=64 * 1024)
    rate_limit_enabled: bool = True

    email_backend: EmailBackend = EmailBackend.SMTP
    email_from: str = "RelatAI <nao-responda@relatai.example>"
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = False
    smtp_ssl: bool = False
    smtp_timeout_seconds: float = Field(default=10, gt=0, le=120)
    # Chave (base64 de 32 bytes) que cifra as senhas das fontes de dados (AES-256-GCM).
    # Para gerar uma chave: `openssl rand -base64 32` (ver .env.example).
    encryption_key: SecretStr | None = None
    encryption_key_id: str = Field(default="k1", pattern=r"^[a-z0-9]{1,16}$")

    # Fontes de dados: conexões a endereços de loopback (127.0.0.1, ::1) são bloqueadas por
    # padrão — dentro de um container apontariam para o próprio RelatAI. Só testes liberam.
    datasource_allow_loopback: bool = False
    # Redes (CIDR, separadas por vírgula) onde podem estar os bancos dos clientes. Vazio: qualquer
    # rede que a política de SSRF aceite. Em produção, restrinja à rede dos bancos (impede usar o
    # “testar conexão” para sondar outros serviços internos).
    datasource_allowed_networks: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Domínios para completar nomes curtos de servidor (ex.: SQLSRV01 → SQLSRV01.empresa.local),
    # como o Windows da empresa faz.
    datasource_dns_search: Annotated[list[str], NoDecode] = Field(default_factory=list)
    datasource_connect_timeout_seconds: int = Field(default=8, ge=1, le=60)

    # Só desenvolvimento: caixa local que captura os e-mails (Mailpit). As telas de acesso mostram
    # um aviso com este link; nunca é exposto fora de RELATAI_ENV=development.
    dev_mailbox_url: str | None = None
    # Envio assíncrono a partir da caixa de saída (tabela email_outbox).
    email_dispatcher_enabled: bool = True
    email_dispatch_interval_seconds: float = Field(default=2, gt=0, le=300)

    # Copilot: o provedor de IA. Nenhum nome de modelo fixo no código — o padrão de cada
    # provedor fica em `app/copilot/factory.py` e pode ser trocado aqui.
    ai_provider: AIProviderKind = AIProviderKind.NONE
    ai_api_key: SecretStr | None = None
    ai_model: str | None = None
    # Modelos reserva (um ou mais, separados por vírgula, em ordem), usados quando o principal
    # está ocupado (503), sem cota (429) ou demorando.
    ai_fallback_model: str | None = None
    ai_base_url: str | None = None
    ai_timeout_seconds: float = Field(default=60, gt=0, le=300)
    # Quanto a IA “pensa” antes de responder (minimal, low, medium, high; “default” = o padrão do
    # modelo). Menos é mais rápido. Padrão no Gemini: low; nos outros, não é enviado.
    ai_reasoning_effort: Literal["minimal", "low", "medium", "high", "default"] | None = None
    # Mensagens ao Copilot por pessoa por dia (controla o custo / a cota gratuita).
    copilot_daily_limit: int = Field(default=20, ge=1, le=10_000)

    log_level: str = "INFO"
    log_format: str = Field(default="console", pattern="^(console|json)$")

    enable_api_docs: bool = True

    # Usados apenas pelo comando `seed-dev` (ambiente de desenvolvimento).
    dev_org_name: str = "Organização Demo"
    dev_admin_email: str = "admin@example.com"
    dev_admin_password: SecretStr | None = None
    dev_admin_name: str = "Administrador Demo"

    @model_validator(mode="before")
    @classmethod
    def _split_cors_origins(cls, data: object) -> object:
        if isinstance(data, dict):
            for key in ("cors_origins", "datasource_allowed_networks", "datasource_dns_search"):
                raw = data.get(key)
                if isinstance(raw, str):
                    data[key] = [o.strip() for o in raw.split(",") if o.strip()]
        return data

    @model_validator(mode="after")
    def _check_networks(self) -> Self:
        for network in self.datasource_allowed_networks:
            try:
                ipaddress.ip_network(network, strict=False)
            except ValueError:
                raise ValueError(
                    f"RELATAI_DATASOURCE_ALLOWED_NETWORKS: “{network}” não é uma rede (CIDR)"
                ) from None
        return self

    @model_validator(mode="after")
    def _enforce_production_safety(self) -> Self:
        if self.env is not Environment.PRODUCTION:
            return self
        # Em produção, o cadastro público fica desligado, salvo se ligado de propósito: as pessoas
        # entram por convite (qualquer um na internet criaria uma empresa e usaria o servidor).
        if "signup_enabled" not in self.model_fields_set:
            self.signup_enabled = False
        problems: list[str] = []
        secret = self.jwt_secret.get_secret_value()
        if len(secret) < 32 or secret == EXAMPLE_JWT_SECRET:
            problems.append(
                "RELATAI_JWT_SECRET precisa ter ao menos 32 caracteres e não ser o exemplo"
            )
        if not self.cookie_secure:
            problems.append("RELATAI_COOKIE_SECURE deve ser true em produção")
        if self.enable_api_docs:
            problems.append("RELATAI_ENABLE_API_DOCS deve ser false em produção")
        if "*" in self.cors_origins:
            problems.append("RELATAI_CORS_ORIGINS não pode conter '*'")
        if self.email_backend is not EmailBackend.SMTP:
            problems.append("RELATAI_EMAIL_BACKEND deve ser smtp em produção")
        key = self.encryption_key.get_secret_value() if self.encryption_key else ""
        if not key or key == EXAMPLE_ENCRYPTION_KEY:
            problems.append("RELATAI_ENCRYPTION_KEY precisa ser definida e não ser o exemplo")
        if self.datasource_allow_loopback:
            problems.append("RELATAI_DATASOURCE_ALLOW_LOOPBACK deve ser false em produção")
        if not self.app_base_url.startswith("https://"):
            problems.append("RELATAI_APP_BASE_URL deve usar https em produção")
        if problems:
            raise ValueError("Configuração insegura para produção: " + "; ".join(problems))
        return self

    @property
    def is_development(self) -> bool:
        return self.env is Environment.DEVELOPMENT

    def app_url(self, path: str) -> str:
        return self.app_base_url.rstrip("/") + path


@lru_cache
def get_settings() -> Settings:
    return Settings()
