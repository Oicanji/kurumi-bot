from __future__ import annotations

import socket
from typing import Any

import pytest

from kurumi.ui.media import (
    SafeResolver,
    UnsafeURLError,
    is_public_ip,
    validate_static_https_url,
)


def _ipv4_info(ip: str, port: int = 443) -> tuple[Any, ...]:
    return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))


def test_is_public_ip_blocks_private_and_loopback() -> None:
    assert is_public_ip("8.8.8.8") is True
    assert is_public_ip("127.0.0.1") is False
    assert is_public_ip("10.0.0.1") is False
    assert is_public_ip("169.254.169.254") is False
    assert is_public_ip("::1") is False
    assert is_public_ip("::ffff:127.0.0.1") is False


def test_validate_static_https_url() -> None:
    assert validate_static_https_url("https://cdn.discordapp.com/a.png") is not None
    assert validate_static_https_url("http://cdn.discordapp.com/a.png") is None
    assert validate_static_https_url("https://localhost/a.png") is None
    assert validate_static_https_url("https://user:pass@example.com/a.png") is None
    assert validate_static_https_url("https://127.0.0.1/a.png") is None


async def test_safe_resolver_blocks_private_dns_resolution() -> None:
    async def fake_private(_host: str, _port: int, _family: int) -> list[tuple[Any, ...]]:
        return [_ipv4_info("10.0.0.5")]

    resolver = SafeResolver(getaddrinfo_fn=fake_private)
    with pytest.raises(UnsafeURLError):
        await resolver.resolve("evil.example.com", 443)

    async def fake_public(_host: str, _port: int, _family: int) -> list[tuple[Any, ...]]:
        return [_ipv4_info("93.184.216.34")]

    ok_resolver = SafeResolver(getaddrinfo_fn=fake_public)
    res = await ok_resolver.resolve("example.com", 443)
    assert res[0]["host"] == "93.184.216.34"
