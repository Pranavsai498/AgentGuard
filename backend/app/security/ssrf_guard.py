"""SSRF-safe URL validator and bounded text fetcher for customer sources."""

from __future__ import annotations

import hashlib
import ipaddress
import socket
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlparse

from app.security.injection_scanner import scan_untrusted_text

if TYPE_CHECKING:
    import httpx

MAX_URL_LENGTH = 2048
MAX_FETCH_BYTES = 200_000
MAX_REDIRECTS = 3
_ALLOWED_SCHEMES = frozenset({"http", "https"})
_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "169.254.169.254",
    }
)
_ALLOWED_CONTENT_PREFIXES = (
    "text/",
    "application/json",
    "application/xml",
    "application/xhtml+xml",
)


class SsrfBlockedError(ValueError):
    """Raised when a URL fails SSRF validation or resolves to a disallowed IP range."""


class UrlFetchError(RuntimeError):
    """Raised when a safe remote URL fetch fails due to network, status, or content limits."""


class _HtmlTextExtractor(HTMLParser):
    """Safe stdlib HTML-to-text extractor stripping script/style blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag.lower() in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript", "svg"} and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            stripped = data.strip()
            if stripped:
                self._parts.append(stripped)

    def get_text(self) -> str:
        return " ".join(self._parts)


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_url(url: str, *, resolve_dns: bool = True) -> str:
    """Validate that url is public http(s) and does not target local/private/metadata IPs."""
    cleaned = url.strip()
    if not cleaned or len(cleaned) > MAX_URL_LENGTH:
        raise SsrfBlockedError("URL must be non-empty and at most 2048 characters.")
    if any(ch in cleaned for ch in ("\\", "\r", "\n", "\t", " ")):
        raise SsrfBlockedError("URL contains disallowed control or whitespace characters.")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        raise SsrfBlockedError("Only http and https URLs are permitted.")
    if parsed.username or parsed.password:
        raise SsrfBlockedError("URLs with embedded credentials are forbidden.")
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    if port not in {80, 443}:
        raise SsrfBlockedError("Only standard HTTP(S) ports 80 and 443 are permitted.")
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SsrfBlockedError("URL must include a valid hostname.")
    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(".localhost"):
        raise SsrfBlockedError("Localhost and cloud metadata hostnames are blocked.")
    if hostname.endswith(".local") or hostname.endswith(".internal"):
        raise SsrfBlockedError("Internal DNS domains are blocked.")

    # Direct IP literal check.
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        if _is_disallowed_ip(literal_ip):
            raise SsrfBlockedError("Private, loopback, or reserved IP addresses are blocked.")
        return cleaned

    if resolve_dns:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        try:
            infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise UrlFetchError(f"Could not resolve hostname '{hostname}'.") from exc
        if not infos:
            raise UrlFetchError(f"Hostname '{hostname}' returned no IP addresses.")
        for info in infos:
            addr_raw = info[4][0]
            try:
                resolved_ip = ipaddress.ip_address(addr_raw)
            except ValueError as exc:
                raise SsrfBlockedError("Invalid resolved IP address.") from exc
            if _is_disallowed_ip(resolved_ip):
                raise SsrfBlockedError(
                    "URL resolves to a private, loopback, or reserved IP address."
                )

    return cleaned


def _extract_readable_text(raw_bytes: bytes, content_type: str) -> str:
    decoded = raw_bytes.decode("utf-8", errors="replace")
    if "html" in content_type.lower():
        parser = _HtmlTextExtractor()
        parser.feed(decoded)
        parser.close()
        return parser.get_text()
    return decoded


@dataclass(frozen=True)
class FetchedUrlSource:
    """Sanitized remote text payload with SHA-256 digest and injection findings."""

    final_url: str
    content_type: str
    byte_length: int
    raw_sha256: str
    extracted_text: str
    injection_flagged: bool
    injection_styles: list[str]
    injection_reasons: list[str]


def fetch_url_safely(
    url: str,
    *,
    max_bytes: int = MAX_FETCH_BYTES,
    timeout_seconds: float = 5.0,
    max_redirects: int = MAX_REDIRECTS,
    resolve_dns: bool = True,
    transport: httpx.BaseTransport | None = None,
) -> FetchedUrlSource:
    """Fetch a public http(s) URL safely with redirect re-validation and injection scanning."""
    import httpx

    current = validate_public_url(url, resolve_dns=resolve_dns)
    timeout = httpx.Timeout(timeout_seconds)

    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        transport=transport,
    ) as client:
        for _hop in range(max_redirects + 1):
            with client.stream(
                "GET",
                current,
                headers={"User-Agent": "AgentGuard-SafeFetcher/1.0"},
            ) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise UrlFetchError("Redirect response missing Location header.")
                    next_url = urljoin(current, location)
                    current = validate_public_url(next_url, resolve_dns=resolve_dns)
                    continue
                if response.status_code >= 400:
                    raise UrlFetchError(f"Remote URL returned HTTP {response.status_code}.")

                ctype = response.headers.get("content-type", "text/plain").split(";", 1)[0].strip()
                if not any(ctype.lower().startswith(p) for p in _ALLOWED_CONTENT_PREFIXES):
                    raise UrlFetchError(f"Unsupported remote content-type '{ctype}'.")

                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise UrlFetchError(f"Remote response exceeds {max_bytes} byte limit.")
                    chunks.append(chunk)
                raw = b"".join(chunks)

                raw_text = _extract_readable_text(raw, ctype)
                scan = scan_untrusted_text(raw_text)
                normalized = unicodedata.normalize("NFKC", raw_text).strip()[:16_000]
                return FetchedUrlSource(
                    final_url=current,
                    content_type=ctype,
                    byte_length=len(raw),
                    raw_sha256=hashlib.sha256(raw).hexdigest(),
                    extracted_text=normalized,
                    injection_flagged=scan.flagged,
                    injection_styles=list(scan.reason_codes),
                    injection_reasons=[f.description for f in scan.findings],
                )

    raise UrlFetchError(f"Exceeded maximum redirects ({max_redirects}).")
