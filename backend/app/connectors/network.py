"""Política de rede das fontes de dados (proteção contra SSRF).

O endereço de uma fonte é digitado por um usuário, então o backend passaria a abrir conexões
para qualquer destino. Aqui resolvemos o DNS UMA vez, validamos todos os IPs resolvidos e o
conector conecta no IP validado (sem nova resolução, o que evita DNS rebinding).

Redes privadas são permitidas (bancos de clientes vivem nelas). Bloqueamos: link-local e
metadados de nuvem, multicast, endereços reservados/não especificados, loopback (salvo em
testes) e o próprio banco interno do RelatAI.
"""

import ipaddress
import socket
from dataclasses import dataclass, field

from sqlalchemy.engine import make_url

from app.core.config import Settings

# Metadados de nuvem que não caem em link-local (ex.: AWS IPv6).
_EXTRA_BLOCKED = {ipaddress.ip_address("fd00:ec2::254")}


class BlockedHostError(Exception):
    pass


class HostNotFoundError(Exception):
    pass


IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def _resolve(host: str, port: int) -> list[IPAddress]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise HostNotFoundError(host) from exc
    addresses: list[IPAddress] = []
    for info in infos:
        address = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
        if address not in addresses:
            addresses.append(address)
    # IPv4 primeiro: é o que a maioria dos bancos corporativos expõe.
    return sorted(addresses, key=lambda a: a.version)


@dataclass(frozen=True)
class NetworkPolicy:
    allow_loopback: bool = False
    protected_endpoints: tuple[tuple[str, int], ...] = field(default_factory=tuple)
    # Vazio: qualquer rede aceita pelas regras abaixo; com redes, só elas.
    allowed_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = ()
    # Domínios tentados quando um nome curto (sem ponto) não resolve sozinho.
    dns_search: tuple[str, ...] = ()

    @classmethod
    def from_settings(cls, settings: Settings) -> "NetworkPolicy":
        urls = [settings.database_url, settings.migration_database_url]
        protected = tuple(
            dict.fromkeys(
                (internal.host or "localhost", internal.port or 5432)
                for internal in (make_url(url) for url in urls if url)
            )
        )
        return cls(
            allow_loopback=settings.datasource_allow_loopback,
            protected_endpoints=protected,
            allowed_networks=tuple(
                ipaddress.ip_network(n, strict=False) for n in settings.datasource_allowed_networks
            ),
            dns_search=tuple(d.strip(".") for d in settings.datasource_dns_search if d.strip(".")),
        )

    def resolve(self, host: str, port: int) -> str:
        """Resolve e valida o destino. Retorna o IP no qual o conector deve se conectar."""
        addresses = self._lookup(host, port)
        for address in addresses:
            self._check(address, port)
        return str(addresses[0])

    def _lookup(self, host: str, port: int) -> list[IPAddress]:
        try:
            return _resolve(host, port)
        except HostNotFoundError:
            if "." in host or ":" in host:
                raise
            for domain in self.dns_search:
                try:
                    return _resolve(f"{host}.{domain}", port)
                except HostNotFoundError:
                    continue
            raise

    def _check(self, address: IPAddress, port: int) -> None:
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        # Loopback primeiro: no Python, "::1" também conta como `is_reserved` (bloco ::/8).
        if self.allowed_networks and not any(
            address.version == network.version and address in network
            for network in self.allowed_networks
        ):
            raise BlockedHostError(str(address))
        if address.is_loopback:
            if not self.allow_loopback:
                raise BlockedHostError(str(address))
        elif (
            address.is_link_local
            or address.is_multicast
            or address.is_unspecified
            or address.is_reserved
            or address in _EXTRA_BLOCKED
        ):
            raise BlockedHostError(str(address))
        for protected_host, protected_port in self.protected_endpoints:
            if port != protected_port:
                continue
            try:
                protected = _resolve(protected_host, protected_port)
            except HostNotFoundError:
                continue
            if address in protected:
                raise BlockedHostError(str(address))
