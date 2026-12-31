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
MAX_URL_EXTRACTED_CHARS = 16_000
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


def _resolve_and_validate_url(
    url: str, *, resolve_dns: bool = True
) -> tuple[str, str | None, str, int, str]:
    """Validate URL once, returning (cleaned_url, pinned_ip, hostname, port, scheme)."""
    cleaned = url.strip()
    if not cleaned or len(cleaned) > MAX_URL_LENGTH:
        raise SsrfBlockedError("URL must be non-empty and at most 2048 characters.")
    if any(ch in cleaned for ch in ("\\", "\r", "\n", "\t", " ")):
        raise SsrfBlockedError("URL contains disallowed control or whitespace characters.")
    try:
        parsed = urlparse(cleaned)
        raw_port = parsed.port
    except ValueError as exc:
        raise SsrfBlockedError("Invalid URL.") from exc
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise SsrfBlockedError("Only http and https URLs are permitted.")
    if parsed.username or parsed.password:
        raise SsrfBlockedError("URLs with embedded credentials are forbidden.")
    port = raw_port if raw_port is not None else (443 if scheme == "https" else 80)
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
        return cleaned, None, hostname, port, scheme

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise UrlFetchError(f"Could not resolve hostname '{hostname}'.") from exc
        if not infos:
            raise UrlFetchError(f"Hostname '{hostname}' returned no IP addresses.")
        validated_ips: list[str] = []
        for info in infos:
            addr_raw = str(info[4][0])
            try:
                resolved_ip = ipaddress.ip_address(addr_raw)
            except ValueError as exc:
                raise SsrfBlockedError("Invalid resolved IP address.") from exc
            if _is_disallowed_ip(resolved_ip):
                raise SsrfBlockedError(
                    "URL resolves to a private, loopback, or reserved IP address."
                )
            validated_ips.append(str(resolved_ip))
        return cleaned, validated_ips[0], hostname, port, scheme

    return cleaned, None, hostname, port, scheme


def validate_public_url(url: str, *, resolve_dns: bool = True) -> str:
    """Validate that url is public http(s) and does not target local/private/metadata IPs."""
    cleaned, _pinned, _host, _port, _scheme = _resolve_and_validate_url(
        url, resolve_dns=resolve_dns
    )
    return cleaned


def _build_pinned_request(
    url: str, *, pinned_ip: str | None, hostname: str, port: int, scheme: str
) -> tuple[str, dict[str, str], dict[str, str]]:
    """Pin outbound URL to the validated IP while preserving Host header and TLS SNI."""
    headers = {"User-Agent": "AgentGuard-SafeFetcher/1.0"}
    extensions: dict[str, str] = {}
    if pinned_ip is None:
        return url, headers, extensions

    parsed = urlparse(url)
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    default_port = 443 if scheme == "https" else 80
    netloc = ip_host if port == default_port else f"{ip_host}:{port}"
    pinned_url = parsed._replace(netloc=netloc).geturl()
    headers["Host"] = hostname if port == default_port else f"{hostname}:{port}"
    if scheme == "https":
        extensions["sni_hostname"] = hostname
    return pinned_url, headers, extensions


def _detect_charset(raw_bytes: bytes, content_type: str) -> str:
    """Resolve response charset from Content-Type, BOM, or HTML meta charset before UTF-8."""
    import codecs
    import re

    ct_match = re.search(r"charset\s*=\s*['\"]?([A-Za-z0-9._-]+)", content_type, re.IGNORECASE)
    if ct_match:
        cand = ct_match.group(1)
        try:
            codecs.lookup(cand)
            return cand
        except LookupError:
            pass
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if "html" in content_type.lower():
        head = raw_bytes[:2048].decode("ascii", errors="ignore")
        meta_match = re.search(
            r"<meta[^>]+charset\s*=\s*['\"]?([A-Za-z0-9._-]+)", head, re.IGNORECASE
        )
        if meta_match:
            cand = meta_match.group(1)
            try:
                codecs.lookup(cand)
                return cand
            except LookupError:
                pass
    return "utf-8"


def _extract_readable_text(raw_bytes: bytes, content_type: str) -> str:
    charset = _detect_charset(raw_bytes, content_type)
    decoded = raw_bytes.decode(charset, errors="replace")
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

    current, pinned_ip, hostname, port, scheme = _resolve_and_validate_url(
        url, resolve_dns=resolve_dns
    )
    timeout = httpx.Timeout(timeout_seconds)

    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        transport=transport,
    ) as client:
        for _hop in range(max_redirects + 1):
            req_url, req_headers, req_extensions = _build_pinned_request(
                current,
                pinned_ip=pinned_ip,
                hostname=hostname,
                port=port,
                scheme=scheme,
            )
            with client.stream(
                "GET",
                req_url,
                headers=req_headers,
                extensions=req_extensions,
            ) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise UrlFetchError("Redirect response missing Location header.")
                    next_url = urljoin(current, location)
                    current, pinned_ip, hostname, port, scheme = _resolve_and_validate_url(
                        next_url, resolve_dns=resolve_dns
                    )
                    continue
                if response.status_code >= 400:
                    raise UrlFetchError(f"Remote URL returned HTTP {response.status_code}.")

                raw_ctype = response.headers.get("content-type", "text/plain")
                ctype = raw_ctype.split(";", 1)[0].strip()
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

                raw_text = _extract_readable_text(raw, raw_ctype)
                # Scan raw unstripped, un-normalized text BEFORE NFKC/strip destroys signals.
                scan = scan_untrusted_text(raw_text)
                normalized = unicodedata.normalize("NFKC", raw_text).strip()
                if len(normalized) > MAX_URL_EXTRACTED_CHARS:
                    raise UrlFetchError(
                        "Fetched page is too long to verify completely "
                        f"(max {MAX_URL_EXTRACTED_CHARS:,} characters)."
                    )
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
