"""SSRF guards (stdlib only)."""
import ipaddress
from urllib.parse import urlparse


def is_public_ip(ip: str) -> bool:
    """Check whether an IP address is globally routable and not multicast.

    Args:
        ip: IPv4 or IPv6 address string.

    Returns:
        True if the address is public and safe for outbound fetching.
    """
    try:
        address = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


def check_url_shape(url: str) -> tuple[str, int]:
    """Validate URL scheme, credentials, hostname, and standard HTTP/HTTPS port.

    Args:
        url: URL string to inspect.

    Returns:
        Tuple of ``(hostname, port)``.

    Raises:
        ValueError: If the URL uses a disallowed scheme, credentials, or non-standard port.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("only http/https URLs are allowed")
    if parsed.username or parsed.password:
        raise ValueError("credentials in URL are not allowed")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port not in (80, 443):
        raise ValueError("non-standard port blocked")
    return parsed.hostname, port
