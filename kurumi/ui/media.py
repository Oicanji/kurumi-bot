from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult

ALLOWED_CONTENT_TYPES = frozenset({"image/png", "image/jpeg", "image/jpg", "image/webp"})
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_REDIRECTS = 3
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_NUMERIC_SOCKET_FLAGS = socket.AI_NUMERICHOST | socket.AI_NUMERICSERV


class UnsafeURLError(ValueError):
    """Raised when an image URL or resolved IP violates SSRF policy."""


def is_public_ip(address: str) -> bool:
    """Return True only if address is a globally routable public IPv4/IPv6 address."""
    cleaned = address.split("%", 1)[0].strip()
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    return bool(
        ip.is_global
        and not (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or ip.is_reserved
        )
    )


def _is_blocked_hostname(hostname: str) -> bool:
    normalized = hostname.strip().lower().rstrip(".")
    if not normalized:
        return True
    return normalized == "localhost" or normalized.endswith(".localhost")


def validate_static_https_url(url: str | None) -> str | None:
    """Validate URL syntax, HTTPS scheme, absence of credentials, and host/literal IP."""
    if not url or not isinstance(url, str):
        return None
    candidate = url.strip()
    if not candidate:
        return None

    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None

    if parsed.scheme.lower() != "https":
        return None
    if parsed.username is not None or parsed.password is not None:
        return None

    try:
        _ = parsed.port
    except ValueError:
        return None

    hostname = parsed.hostname
    if not hostname or _is_blocked_hostname(hostname):
        return None

    try:
        ipaddress.ip_address(hostname.split("%", 1)[0])
    except ValueError:
        pass
    else:
        if not is_public_ip(hostname):
            return None

    return candidate


async def _default_getaddrinfo(
    host: str,
    port: int,
    family: int,
) -> list[tuple[Any, ...]]:
    loop = asyncio.get_running_loop()
    return await loop.getaddrinfo(
        host,
        port,
        family=family,
        type=socket.SOCK_STREAM,
    )


class SafeResolver(AbstractResolver):
    """aiohttp resolver that validates every resolved IP before TCP connection."""

    def __init__(
        self,
        getaddrinfo_fn: Callable[[str, int, int], Awaitable[list[tuple[Any, ...]]]] | None = None,
    ) -> None:
        self._getaddrinfo = getaddrinfo_fn or _default_getaddrinfo

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: socket.AddressFamily = socket.AF_UNSPEC,
    ) -> list[ResolveResult]:
        if not host or _is_blocked_hostname(host):
            raise UnsafeURLError("Blocked destination host.")

        try:
            infos = await self._getaddrinfo(host, port, int(family))
        except OSError as exc:
            raise UnsafeURLError("Host resolution failed.") from exc

        if not infos:
            raise UnsafeURLError("Host resolution returned no addresses.")

        results: list[ResolveResult] = []
        for res_family, _, proto, _, sockaddr in infos:
            if res_family == socket.AF_INET6:
                if len(sockaddr) < 2:
                    continue
                ip_str = str(sockaddr[0])
                res_port = int(sockaddr[1])
                if len(sockaddr) >= 4 and sockaddr[3]:
                    raise UnsafeURLError("Scoped link-local IPv6 destination is not permitted.")
            elif res_family == socket.AF_INET:
                ip_str = str(sockaddr[0])
                res_port = int(sockaddr[1])
            else:
                continue

            if not is_public_ip(ip_str):
                raise UnsafeURLError("Destination resolved to a non-public IP address.")

            results.append(
                {
                    "hostname": host,
                    "host": ip_str,
                    "port": res_port,
                    "family": res_family,
                    "proto": proto,
                    "flags": _NUMERIC_SOCKET_FLAGS,
                }
            )

        if not results:
            raise UnsafeURLError("No valid public IP addresses resolved.")

        return results

    async def close(self) -> None:
        return None


def create_safe_http_session() -> aiohttp.ClientSession:
    """Create an aiohttp ClientSession pinned to SafeResolver with DNS caching disabled."""
    connector = aiohttp.TCPConnector(
        resolver=SafeResolver(),
        use_dns_cache=False,
    )
    return aiohttp.ClientSession(connector=connector, trust_env=False)


def _session_has_safe_resolver(session: aiohttp.ClientSession) -> bool:
    connector = getattr(session, "connector", None)
    resolver = getattr(connector, "_resolver", None)
    return isinstance(resolver, SafeResolver)


async def fetch_image_bytes(
    session: aiohttp.ClientSession,
    url: str | None,
    *,
    max_bytes: int = MAX_IMAGE_BYTES,
    max_redirects: int = MAX_REDIRECTS,
    resolver: SafeResolver | None = None,
) -> bytes | None:
    """Download a public HTTPS image with SSRF defense, manual redirect checks, and streaming byte cap."""
    current_url = validate_static_https_url(url)
    if current_url is None:
        return None

    use_preflight_resolver = resolver is not None or not _session_has_safe_resolver(session)
    active_resolver = (
        resolver if resolver is not None else (SafeResolver() if use_preflight_resolver else None)
    )

    timeout = aiohttp.ClientTimeout(total=5)
    visited: set[str] = {current_url}

    try:
        for hop in range(max_redirects + 1):
            parsed = urlsplit(current_url)
            hostname = parsed.hostname
            if not hostname:
                return None
            port = parsed.port or 443

            if active_resolver is not None:
                await active_resolver.resolve(hostname, port)

            redirect_location: str | None = None
            async with session.get(
                current_url,
                timeout=timeout,
                allow_redirects=False,
            ) as resp:
                if resp.status in REDIRECT_STATUSES:
                    if hop >= max_redirects:
                        return None
                    redirect_location = resp.headers.get("Location")
                elif resp.status != 200:
                    return None
                else:
                    content_type = (
                        (resp.headers.get("Content-Type") or "")
                        .split(";")[0]
                        .strip()
                        .lower()
                    )
                    if content_type and content_type not in ALLOWED_CONTENT_TYPES:
                        return None

                    content_length = resp.headers.get("Content-Length")
                    if (
                        content_length
                        and content_length.isdigit()
                        and int(content_length) > max_bytes
                    ):
                        return None

                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in resp.content.iter_chunked(65536):
                        total += len(chunk)
                        if total > max_bytes:
                            return None
                        chunks.append(chunk)
                    return b"".join(chunks)

            if not redirect_location:
                return None

            next_url = validate_static_https_url(urljoin(current_url, redirect_location))
            if next_url is None or next_url in visited:
                return None

            visited.add(next_url)
            current_url = next_url

        return None
    except (UnsafeURLError, aiohttp.ClientError, TimeoutError, OSError, ValueError):
        return None
