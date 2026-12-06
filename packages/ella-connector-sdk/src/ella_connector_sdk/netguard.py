"""SSRF controls for HTTP connectors: host allow-list and blocked address ranges.

The host allow-list is the main control. On top of it, link-local and cloud metadata
addresses are refused unless an administrator allows them, and so is loopback. Hosts are
resolved before each request and every address they resolve to is checked.

Known gap: the check resolves the name and the HTTP client resolves it again when it
connects, so a DNS answer that changes between the two is not caught. Pin the host to an
address in the egress proxy where that matters.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass, field

from .errors import EgressDenied

Resolver = Callable[[str], list[str]]

_METADATA = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("169.254.170.2"),
    ipaddress.ip_address("fd00:ec2::254"),
    ipaddress.ip_address("100.100.100.200"),
    ipaddress.ip_address("192.0.0.192"),
}


def system_resolver(host: str) -> list[str]:
    try:
        return sorted(
            {str(i[4][0]) for i in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
        )
    except OSError as e:
        raise EgressDenied("host does not resolve") from e


def _unmap(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        return addr.ipv4_mapped
    return addr


@dataclass(frozen=True)
class SsrfPolicy:
    allow_hosts: frozenset[str]
    allow_link_local: bool = False
    allow_loopback: bool = False
    resolver: Resolver = field(default=system_resolver, compare=False)

    def check_host(self, host: str) -> None:
        if host.lower() not in {h.lower() for h in self.allow_hosts}:
            raise EgressDenied("host is not on the allow-list")
        try:
            literal = [str(ipaddress.ip_address(host.strip("[]")))]
        except ValueError:
            literal = None
        for raw in literal or self.resolver(host):
            addr = _unmap(ipaddress.ip_address(raw))
            if addr in _METADATA and not self.allow_link_local:
                raise EgressDenied("metadata address is blocked")
            if (addr.is_link_local or addr.is_unspecified or addr.is_multicast) and not (
                self.allow_link_local and addr.is_link_local
            ):
                raise EgressDenied("link-local, unspecified or multicast address is blocked")
            if addr.is_loopback and not self.allow_loopback:
                raise EgressDenied("loopback address is blocked")
