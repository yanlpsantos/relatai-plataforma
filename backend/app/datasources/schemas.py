import uuid
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from app.connectors.base import ConnectorKind, SslMode
from app.connectors.registry import connector_class

OracleIdentifier = Literal["service_name", "sid"]


class ConnectionOptions(BaseModel):
    # Vazio: o padrão do tipo de banco (ver `ConnectorKindOut.ssl_modes`).
    ssl_mode: SslMode | None = None
    # Só Oracle: o campo "database" é o nome do serviço (padrão) ou o SID.
    oracle_identifier: OracleIdentifier | None = None


class ConnectionFields(BaseModel):
    kind: ConnectorKind
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(ge=1, le=65535)
    database: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    options: ConnectionOptions = Field(default_factory=ConnectionOptions)

    @field_validator("host")
    @classmethod
    def _host(cls, value: str) -> str:
        value = value.strip()
        if "://" in value or "/" in value:
            raise ValueError("Informe só o endereço do servidor, sem http:// nem barras.")
        if any(ch.isspace() for ch in value):
            raise ValueError("O endereço não pode ter espaços.")
        if "\\" in value:
            raise ValueError(
                "Informe só o endereço do servidor, sem o nome da instância. Para uma instância "
                "nomeada do SQL Server, use a porta dela (o TI sabe informar)."
            )
        return value

    @field_validator("database", "username")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Campo obrigatório.")
        return value

    @model_validator(mode="after")
    def _options_for_kind(self) -> Self:
        """Completa as opções com os padrões do banco e descarta as que não se aplicam a ele."""
        connector = connector_class(self.kind)
        ssl_mode = self.options.ssl_mode or connector.ssl_modes[0]
        if ssl_mode not in connector.ssl_modes:
            raise ValueError(f"Opção de conexão segura indisponível para {connector.label}.")
        identifier = None
        if self.kind is ConnectorKind.ORACLE:
            identifier = self.options.oracle_identifier or "service_name"
        self.options = ConnectionOptions(ssl_mode=ssl_mode, oracle_identifier=identifier)
        return self


class DataSourceCreate(ConnectionFields):
    name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=1, max_length=1024)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return " ".join(value.split())


class DataSourceUpdate(ConnectionFields):
    name: str = Field(min_length=2, max_length=120)
    # Vazio ou ausente: mantém a senha já guardada.
    password: str | None = Field(default=None, max_length=1024)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return " ".join(value.split())


class ConnectionTestRequest(ConnectionFields):
    password: str | None = Field(default=None, max_length=1024)
    # Ao editar sem redigitar a senha, o teste usa a senha guardada desta fonte.
    data_source_id: uuid.UUID | None = None


class ConnectionTestOut(BaseModel):
    ok: bool
    message: str
    category: str | None = None
    detail: str | None = None
    latency_ms: int | None = None
    server_version: str | None = None
    read_only: bool | None = None


class ConnectorKindOut(BaseModel):
    kind: ConnectorKind
    label: str
    default_port: int
    # Opções de conexão segura aceitas; a primeira é o padrão.
    ssl_modes: list[SslMode]


class DataSourceOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    kind_label: str
    host: str
    port: int
    database: str
    username: str
    options: ConnectionOptions
    has_password: bool = True
    status: Literal["untested", "ok", "error"]
    last_tested_at: datetime | None
    last_test_message: str | None
    last_test_category: str | None
    server_version: str | None
    read_only: bool | None
    discovered_at: datetime | None
    discovered_table_count: int | None
    created_at: datetime
    updated_at: datetime
