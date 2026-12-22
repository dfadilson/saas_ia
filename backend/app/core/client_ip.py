"""Real client IP behind Cloudflare.

Cloudflare overwrites `CF-Connecting-IP` with the visitor's address, and the origin firewall only accepts Cloudflare's ranges,
so a request that reaches the API through our own proxy chain carries a trustworthy value. The header is honoured ONLY when
`TRUST_CF_CONNECTING_IP` is on AND the direct peer is a private/loopback address (Traefik or the Next.js proxy on the Docker
network). A peer from the public internet can never choose its own identity by sending the header.
"""
import ipaddress

from fastapi import Request

from app.core.config import Settings, get_settings


def _parse(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address((raw or "").strip())
    except ValueError:
        return None


def _bucket(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    """IPv6 visitors are grouped by /64 (one subscriber owns a whole /64), so rotating addresses does not dodge limits."""
    if isinstance(address, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


def client_ip(request: Request, settings: Settings | None = None) -> str:
    """Identity used for rate limiting and abuse counters. Never used for authorization."""
    active = settings or get_settings()
    peer = _parse(request.client.host if request.client else None)
    if peer is None:
        return "unknown"
    if active.TRUST_CF_CONNECTING_IP and (peer.is_private or peer.is_loopback):
        forwarded = _parse(request.headers.get("cf-connecting-ip"))
        if forwarded is not None:
            return _bucket(forwarded)
    return _bucket(peer)
