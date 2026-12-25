"""Bounded reachability checks for HTTPS citations. Never follow redirects or read bodies."""

import ipaddress
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor, wait
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from app.tools.evidence import public_link

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="citation")
_context = ssl.create_default_context()


def probe(url):
    if not public_link(url) or len(url) > 2048:
        return "unchecked"
    try:
        parts = urlsplit(url)
        host = parts.hostname.rstrip(".")
        if (
            parts.scheme != "https"
            or parts.port not in (None, 443)
            or host.endswith((".test", ".invalid", ".example", ".localhost"))
            or host in {"example.org", "example.net", "example.com"}
        ):
            return "unchecked"
        # Pin a public IPv4 endpoint. Preserve the original hostname for TLS and Host.
        addresses = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
        if not addresses or not all(
            ipaddress.IPv4Address(a[4][0]).is_global
            and not ipaddress.IPv4Address(a[4][0]).is_multicast
            for a in addresses
        ):
            return "unchecked"
        connection = HTTPSConnection(host, timeout=2, context=_context)
        try:
            with socket.create_connection(addresses[0][4], timeout=2) as sock:
                connection.sock = _context.wrap_socket(sock, server_hostname=host)
                path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
                connection.request(
                    "GET", path, headers={"Range": "bytes=0-0", "Connection": "close"}
                )
                with connection.getresponse() as response:
                    status = response.status
        finally:
            connection.close()
    except (HTTPException, OSError, ValueError, UnicodeError):
        return "unconfirmed"
    if status in (404, 410):
        return "missing"
    if status in (401, 403, 429):
        return "restricted"
    if 300 <= status < 400:
        return "redirect"
    return "reachable" if 200 <= status < 300 else "unconfirmed"


def check_links(sources, cited):
    checks = {
        s["id"]: _pool.submit(probe, s["url"])
        for s in sources
        if s["id"] in cited and s.get("url") and not s.get("link_status")
    }
    if not checks:
        return sources
    done, pending = wait(checks.values(), timeout=5)
    for future in pending:
        future.cancel()
    results = {
        key: f.result() if f in done and not f.exception() else "unconfirmed"
        for key, f in checks.items()
    }
    return [{**s, "link_status": results[s["id"]]} if s["id"] in results else s for s in sources]
