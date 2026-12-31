"""Content-validated customer file ingestion (txt, csv, pdf, docx) with injection scanning."""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from app.core.config import Settings
from app.security.injection_scanner import scan_untrusted_text
from app.services.language_detection import detect_language

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = frozenset({".txt", ".csv", ".pdf", ".docx"})
MAX_PDF_PAGES = 20
MAX_CSV_ROWS = 500
MAX_DOCX_UNCOMPRESSED_BYTES = 15_000_000
MAX_EXTRACTED_CHARS = 24_000
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_BINARY_DISGUISE_PREFIXES = (
    b"%PDF-",
    b"PK\x03\x04",
    b"\x7fELF",
    b"MZ",
    b"\x89PNG",
    b"\xff\xd8\xff",
)


class FileValidationError(ValueError):
    """Raised when an uploaded file fails type, magic-byte, size, page, or zip-bomb checks."""


@dataclass(frozen=True)
class IngestedFileResult:
    """Validated, scanned, normalized file extraction record."""

    file_id: str
    safe_filename: str
    detected_type: str
    byte_length: int
    page_count: int | None
    raw_sha256: str
    extracted_text: str
    injection_flagged: bool
    injection_styles: list[str]
    injection_reasons: list[str]
    storage_backend: str
    storage_path: str | None
    detected_language: str = "en"
    detected_languages: list[str] = field(default_factory=list)
    is_mixed_language: bool = False


def _sanitize_filename(filename: str) -> str:
    base = Path(filename).name.strip() or "upload.txt"
    cleaned = _SAFE_FILENAME_RE.sub("_", base)
    stem = Path(cleaned).stem
    suffix = Path(cleaned).suffix
    if len(cleaned) <= 96:
        return cleaned
    max_stem = max(1, 96 - len(suffix))
    return f"{stem[:max_stem]}{suffix}"


def _sanitize_display_filename(filename: str) -> str:
    """Keep Unicode (Indic) filenames readable for labels while stripping control/path chars."""
    base = Path(filename).name.strip() or "upload.txt"
    cleaned = "".join(ch for ch in base if ch.isprintable() and ch not in '/\\:*?"<>|').strip()
    return cleaned[:96] or "upload.txt"


def _extract_pdf_text(raw: bytes) -> tuple[str, int]:
    if not raw.startswith(b"%PDF-"):
        raise FileValidationError("PDF file failed magic-byte check (expected %PDF- header).")
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw))
    except Exception as exc:
        raise FileValidationError("Corrupted or unreadable PDF document.") from exc
    if reader.is_encrypted:
        raise FileValidationError("Encrypted PDFs are not supported.")
    pages = len(reader.pages)
    if pages == 0:
        raise FileValidationError("PDF document contains no readable pages.")
    if pages > MAX_PDF_PAGES:
        raise FileValidationError(f"PDF exceeds maximum page limit ({MAX_PDF_PAGES} pages).")
    parts: list[str] = []
    for page in reader.pages:
        parts.append(page.extract_text() or "")
    return "\n".join(parts), pages


def _extract_docx_text(raw: bytes) -> str:
    if not raw.startswith(b"PK\x03\x04"):
        raise FileValidationError("DOCX file failed ZIP magic-byte check.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            infos = zf.infolist()
            if len(infos) > 512:
                raise FileValidationError("DOCX archive contains too many entries.")
            names = {info.filename for info in infos}
            if "word/document.xml" not in names:
                raise FileValidationError("ZIP archive is not a valid DOCX document.")
            total_actual = 0
            for info in infos:
                if info.is_dir():
                    continue
                with zf.open(info, "r") as member:
                    while True:
                        chunk = member.read(65_536)
                        if not chunk:
                            break
                        total_actual += len(chunk)
                        if total_actual > MAX_DOCX_UNCOMPRESSED_BYTES:
                            raise FileValidationError(
                                "DOCX uncompressed content exceeds safety limit."
                            )
            if len(raw) > 0 and total_actual > len(raw) * 100 and total_actual > 1_000_000:
                raise FileValidationError("DOCX compression ratio exceeds safety limit.")
    except zipfile.BadZipFile as exc:
        raise FileValidationError("Corrupted or invalid DOCX archive.") from exc

    try:
        import docx

        document = docx.Document(io.BytesIO(raw))
    except Exception as exc:
        raise FileValidationError("Unable to parse DOCX document.") from exc

    lines: list[str] = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def _extract_plain_or_csv(raw: bytes, ext: str) -> str:
    if any(raw.startswith(prefix) for prefix in _BINARY_DISGUISE_PREFIXES):
        raise FileValidationError(f"Binary payload disguised as '{ext}' is rejected.")
    if b"\x00" in raw:
        raise FileValidationError("Binary null bytes detected in text/CSV upload.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FileValidationError("Text/CSV upload must be valid UTF-8.") from exc

    if ext == ".csv":
        sample = io.StringIO(text)
        reader = csv.reader(sample)
        rows: list[str] = []
        try:
            for idx, row in enumerate(reader):
                if idx >= MAX_CSV_ROWS:
                    raise FileValidationError(
                        f"CSV has too many rows (max {MAX_CSV_ROWS}) to verify completely. "
                        "Please split it."
                    )
                if row:
                    rows.append(" | ".join(cell.strip() for cell in row))
        except csv.Error as exc:
            raise FileValidationError("Invalid CSV file.") from exc
        return "\n".join(rows)
    return text


def _upload_to_private_supabase_bucket(
    *,
    settings: Settings,
    org_id: str,
    file_id: str,
    safe_filename: str,
    raw: bytes,
    content_type: str,
) -> tuple[str, str | None]:
    """Upload raw file to private Supabase Storage when backend service key is configured."""
    if (
        settings.local_only_mode
        or not settings.supabase_url
        or "your-project-ref" in settings.supabase_url
        or settings.supabase_service_role_key is None
    ):
        return "local_hash_only", None

    service_key = settings.supabase_service_role_key.get_secret_value().strip()
    if not service_key or service_key.startswith("your-"):
        return "local_hash_only", None

    bucket = "agentguard-customer-uploads"
    object_path = f"{org_id}/{file_id}_{safe_filename}"
    upload_url = f"{settings.supabase_url.rstrip('/')}/storage/v1/object/{bucket}/{object_path}"
    import httpx

    try:
        with httpx.Client(timeout=httpx.Timeout(10.0)) as client:
            resp = client.post(
                upload_url,
                content=raw,
                headers={
                    "Authorization": f"Bearer {service_key}",
                    "apikey": service_key,
                    "Content-Type": content_type,
                    "x-upsert": "false",
                },
            )
        if resp.status_code in {200, 201}:
            return "supabase_storage", f"{bucket}/{object_path}"
        logger.warning(
            "Supabase Storage upload returned non-2xx",
            extra={"status_code": resp.status_code},
        )
    except httpx.HTTPError:
        logger.warning("Supabase Storage upload failed; falling back to hash-only record")
    return "local_hash_only", None


def delete_supabase_storage_object(
    *,
    settings: Settings,
    storage_path: str,
) -> bool:
    """Delete a stored object from Supabase Storage; log failures without crashing deletion."""
    if (
        not storage_path
        or settings.local_only_mode
        or not settings.supabase_url
        or "your-project-ref" in settings.supabase_url
        or settings.supabase_service_role_key is None
    ):
        return False

    service_key = settings.supabase_service_role_key.get_secret_value().strip()
    if not service_key or service_key.startswith("your-"):
        return False

    cleaned = storage_path.lstrip("/")
    if "/" not in cleaned:
        return False
    bucket, object_path = cleaned.split("/", 1)
    delete_url = f"{settings.supabase_url.rstrip('/')}/storage/v1/object/{bucket}/{object_path}"
    import httpx

    try:
        with httpx.Client(timeout=httpx.Timeout(10.0)) as client:
            resp = client.delete(
                delete_url,
                headers={
                    "Authorization": f"Bearer {service_key}",
                    "apikey": service_key,
                },
            )
        if resp.status_code in {200, 204, 404}:
            return True
        logger.warning(
            "Supabase Storage delete returned non-2xx; object may remain for retry",
            extra={"status_code": resp.status_code, "storage_path": cleaned[:200]},
        )
        return False
    except httpx.HTTPError:
        logger.warning(
            "Supabase Storage delete failed; object may remain for retry",
            extra={"storage_path": cleaned[:200]},
        )
        return False


def validate_and_ingest_file(
    *,
    filename: str,
    raw_bytes: bytes,
    org_id: str,
    max_file_bytes: int,
    settings: Settings,
) -> IngestedFileResult:
    """Validate content type/magic bytes, extract text safely, scan for injection."""
    safe_name = _sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise FileValidationError(
            f"Unsupported file extension '{ext or 'none'}'. Allowed: .txt, .csv, .pdf, .docx."
        )
    if len(raw_bytes) == 0:
        raise FileValidationError("Uploaded file is empty.")
    if len(raw_bytes) > max_file_bytes:
        raise FileValidationError(
            f"Uploaded file exceeds size limit ({len(raw_bytes)} > {max_file_bytes} bytes)."
        )

    page_count: int | None = None
    content_type = "text/plain"
    if ext == ".pdf":
        raw_text, page_count = _extract_pdf_text(raw_bytes)
        detected_type = "pdf"
        content_type = "application/pdf"
    elif ext == ".docx":
        raw_text = _extract_docx_text(raw_bytes)
        detected_type = "docx"
        content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif ext == ".csv":
        raw_text = _extract_plain_or_csv(raw_bytes, ext)
        detected_type = "csv"
        content_type = "text/csv"
    else:
        raw_text = _extract_plain_or_csv(raw_bytes, ext)
        detected_type = "txt"

    if not raw_text.strip():
        raise FileValidationError("Uploaded file contained no extractable text.")

    # Scan raw unstripped, un-normalized text BEFORE NFKC/strip destroys obfuscation signals.
    scan = scan_untrusted_text(raw_text)
    normalized_full = unicodedata.normalize("NFKC", raw_text).strip()
    if len(normalized_full) > MAX_EXTRACTED_CHARS:
        raise FileValidationError(
            f"File is too long to verify completely (max {MAX_EXTRACTED_CHARS:,} characters). "
            "Please split it."
        )
    lang_info = detect_language(normalized_full)
    normalized = normalized_full
    display_name = _sanitize_display_filename(filename)
    file_id = str(uuid4())
    storage_backend, storage_path = _upload_to_private_supabase_bucket(
        settings=settings,
        org_id=org_id,
        file_id=file_id,
        safe_filename=safe_name,
        raw=raw_bytes,
        content_type=content_type,
    )
    return IngestedFileResult(
        file_id=file_id,
        safe_filename=display_name,
        detected_type=detected_type,
        byte_length=len(raw_bytes),
        page_count=page_count,
        raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        extracted_text=normalized,
        injection_flagged=scan.flagged,
        injection_styles=list(scan.reason_codes),
        injection_reasons=[f.description for f in scan.findings],
        storage_backend=storage_backend,
        storage_path=storage_path,
        detected_language=lang_info.primary_language,
        detected_languages=list(lang_info.detected_languages),
        is_mixed_language=lang_info.is_mixed,
    )
