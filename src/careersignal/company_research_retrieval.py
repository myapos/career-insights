"""Offline-safe URL and retrieval policy for company research."""

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_URL_LENGTH = 2048
MAX_HOST_LENGTH = 253
MAX_RESPONSE_BYTES = 1_000_000
MAX_SOURCE_COUNT = 20
MAX_REDIRECTS = 3
ALLOWED_CONTENT_TYPES = frozenset(
    {"text/plain", "text/html", "application/xhtml+xml"}
)


@dataclass(frozen=True)
class URLPolicyResult:
    """The result of validating an approved source URL."""

    allowed: bool
    reason: str
    normalized_url: str


def _public_address(address: str) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return parsed.is_global


def validate_source_url(
    url: str,
    *,
    resolver: object = socket,
) -> URLPolicyResult:
    """Reject unsafe schemes, hosts, ports, and resolved private addresses."""
    if len(url) > MAX_URL_LENGTH:
        return URLPolicyResult(False, "url_too_long", "")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return URLPolicyResult(False, "invalid_url", "")
    if parts.scheme != "https":
        return URLPolicyResult(False, "scheme_not_allowed", "")
    if parts.username or parts.password:
        return URLPolicyResult(False, "userinfo_not_allowed", "")
    if port not in (None, 443):
        return URLPolicyResult(False, "port_not_allowed", "")
    host = parts.hostname
    if host is None or len(host) > MAX_HOST_LENGTH:
        return URLPolicyResult(False, "invalid_host", "")
    if host.casefold().endswith(".localhost"):
        return URLPolicyResult(False, "private_host", "")
    try:
        getaddrinfo = getattr(resolver, "getaddrinfo")
        addresses = getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, AttributeError):
        return URLPolicyResult(False, "dns_unavailable", "")
    resolved = {
        str(address[4][0]) for address in addresses if len(address) > 4
    }
    if not resolved or not all(
        _public_address(address) for address in resolved
    ):
        return URLPolicyResult(False, "private_or_non_public_address", "")
    normalized = f"https://{host}{parts.path or '/'}"
    if parts.query:
        normalized = f"{normalized}?{parts.query}"
    return URLPolicyResult(True, "approved", normalized)
