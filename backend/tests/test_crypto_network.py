import base64
import ipaddress

import pytest
from pydantic import SecretStr

from app.connectors import network
from app.connectors.base import FailureCategory
from app.connectors.network import BlockedHostError, HostNotFoundError, NetworkPolicy
from app.connectors.postgres import classify
from app.core.config import Settings
from app.core.crypto import CryptoConfigError, DecryptionError, SecretBox

# --- Criptografia -------------------------------------------------------------------------------


def test_secret_roundtrip_is_bound_to_context(settings: Settings) -> None:
    box = SecretBox.from_settings(settings)
    token = box.encrypt("senha-do-banco", context="datasource:org-a:1")

    assert token.startswith("v1:k1:")
    assert "senha-do-banco" not in token
    assert box.decrypt(token, context="datasource:org-a:1") == "senha-do-banco"
    # O mesmo segredo cifrado não vale para outro registro/organização.
    with pytest.raises(DecryptionError):
        box.decrypt(token, context="datasource:org-b:1")


def test_encryption_uses_random_nonce(settings: Settings) -> None:
    box = SecretBox.from_settings(settings)
    assert box.encrypt("x", context="c") != box.encrypt("x", context="c")


def test_tampered_or_unknown_ciphertexts_are_rejected(settings: Settings) -> None:
    box = SecretBox.from_settings(settings)
    token = box.encrypt("segredo", context="c")
    version, key_id, payload = token.split(":", 2)
    raw = bytearray(base64.urlsafe_b64decode(payload))
    raw[-1] ^= 1
    tampered = f"{version}:{key_id}:{base64.urlsafe_b64encode(bytes(raw)).decode()}"
    for bad in (tampered, f"v1:k9:{payload}", "v2:k1:abc", "lixo"):
        with pytest.raises(DecryptionError):
            box.decrypt(bad, context="c")


@pytest.mark.parametrize("key", [None, "curta", "não-é-base64!!"])
def test_invalid_key_configuration(settings: Settings, key: str | None) -> None:
    broken = settings.model_copy(update={"encryption_key": SecretStr(key) if key else None})
    with pytest.raises(CryptoConfigError):
        SecretBox.from_settings(broken)


# --- Política de rede (SSRF) ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "ip",
    [
        "169.254.169.254",  # metadados de nuvem
        "fe80::1",
        "0.0.0.0",  # noqa: S104
        "224.0.0.1",
        "::ffff:127.0.0.1",  # loopback disfarçado de IPv6
        "127.0.0.1",
        "fd00:ec2::254",
    ],
)
def test_dangerous_addresses_are_blocked(ip: str) -> None:
    with pytest.raises(BlockedHostError):
        NetworkPolicy(allow_loopback=False)._check(ipaddress.ip_address(ip), 5432)


@pytest.mark.parametrize("ip", ["10.0.0.5", "172.18.0.3", "192.168.1.20", "200.160.2.3"])
def test_private_and_public_networks_are_allowed(ip: str) -> None:
    NetworkPolicy(allow_loopback=False)._check(ipaddress.ip_address(ip), 5432)


def test_ipv6_loopback_follows_loopback_rule() -> None:
    NetworkPolicy(allow_loopback=True)._check(ipaddress.ip_address("::1"), 5433)
    with pytest.raises(BlockedHostError):
        NetworkPolicy(allow_loopback=False)._check(ipaddress.ip_address("::1"), 5433)


def test_internal_database_endpoint_is_protected() -> None:
    policy = NetworkPolicy(allow_loopback=True, protected_endpoints=(("127.0.0.1", 5432),))
    with pytest.raises(BlockedHostError):
        policy.resolve("127.0.0.1", 5432)
    assert policy.resolve("127.0.0.1", 5433) == "127.0.0.1"  # outra porta: permitido


def test_unknown_host() -> None:
    with pytest.raises(HostNotFoundError):
        NetworkPolicy().resolve("servidor-que-nao-existe.invalid", 5432)


# --- Tradução de erros do driver ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "category"),
    [
        ('FATAL:  password authentication failed for user "x"', FailureCategory.AUTH_FAILED),
        ('FATAL:  database "folha" does not exist', FailureCategory.DATABASE_NOT_FOUND),
        (
            'FATAL:  permission denied for database "folha"',
            FailureCategory.DATABASE_ACCESS_DENIED,
        ),
        ("no pg_hba.conf entry for host", FailureCategory.NOT_ALLOWED),
        ("server does not support SSL, but SSL was required", FailureCategory.SSL_ERROR),
        ("connection timeout expired", FailureCategory.TIMEOUT),
        ("Connection refused", FailureCategory.CONNECTION_REFUSED),
        ("algo inesperado", FailureCategory.UNKNOWN),
    ],
)
def test_driver_errors_are_classified(message: str, category: FailureCategory) -> None:
    assert classify(message) == category


def test_short_host_names_use_the_search_domains(monkeypatch: pytest.MonkeyPatch) -> None:
    known = {"sqlsrv01.empresa.local": "192.168.1.20"}

    def fake_resolve(host: str, port: int) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
        if host not in known:
            raise HostNotFoundError(host)
        return [ipaddress.ip_address(known[host])]

    monkeypatch.setattr(network, "_resolve", fake_resolve)
    policy = NetworkPolicy(dns_search=("outra.local", "empresa.local"))
    assert policy.resolve("sqlsrv01", 1433) == "192.168.1.20"
    # Sem domínios, ou com um nome já completo, não completa nada.
    with pytest.raises(HostNotFoundError):
        NetworkPolicy().resolve("sqlsrv01", 1433)
    with pytest.raises(HostNotFoundError):
        policy.resolve("sqlsrv01.outra.local", 1433)
