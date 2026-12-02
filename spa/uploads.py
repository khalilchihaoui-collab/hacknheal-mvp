"""Validated media uploads.

Only three things are accepted: JPEG/PNG/WebP images and PDF documents.  Images are
re-encoded (which strips EXIF and shrinks phone photos) and stored under
``media/uploads/<user>/`` with a random name.  The original filename is kept only as
display metadata -- it is never used to build a path.

The old demo served any client-supplied ``local_ref``.  That was a local-file read
primitive.  This module and the hardened ``/api/media`` endpoint resolve paths against
a single media root and reject anything that escapes it.
"""
from __future__ import annotations

import hashlib
import io
import re
import uuid
from pathlib import Path
from typing import Any, Optional

from .records import DOCUMENT_CATEGORIES, clean_uid

ROOT = Path(__file__).resolve().parent.parent
MEDIA_ROOT = ROOT / "media"
UPLOAD_ROOT = MEDIA_ROOT / "uploads"

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_IMAGE_SIDE = 1600
IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp"}
PDF_MIME = "application/pdf"


class UploadError(ValueError):
    pass


def _safe_name(name: str) -> str:
    base = Path(str(name or "fichier")).name
    return re.sub(r"[^A-Za-z0-9._ -]", "_", base)[:120] or "fichier"


def _relative(path: Path) -> str:
    return path.resolve().relative_to(ROOT.resolve()).as_posix()


def resolve_media(relative: str) -> Path:
    """Resolve a stored path and refuse anything outside ``media/``."""
    candidate = (ROOT / str(relative or "")).resolve()
    root = MEDIA_ROOT.resolve()
    if candidate == root or root not in candidate.parents:
        raise UploadError("media path escapes the media root")
    return candidate


def _detect_image(data: bytes) -> Optional[str]:
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise UploadError("image processing is unavailable on this server") from exc
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            fmt = (im.format or "").upper()
    except Exception as exc:
        raise UploadError("the image is not readable") from exc
    return {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}.get(fmt)


def _encode_image(data: bytes) -> tuple[bytes, str]:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGB")
        im.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=85, optimize=True)
        return out.getvalue(), "image/jpeg"


def save_upload(
    uid: str,
    data: bytes,
    filename: str,
    content_type: str,
    category: str,
    document_date: Optional[str] = None,
    event_date: Optional[str] = None,
    notes: str = "",
    label_fr: str = "",
) -> dict[str, Any]:
    uid = clean_uid(uid)
    if category not in DOCUMENT_CATEGORIES:
        raise UploadError("unknown document category")
    if not data:
        raise UploadError("empty file")

    declared = (content_type or "").split(";")[0].strip().lower()
    is_pdf = data.startswith(b"%PDF-")
    image_mime = None if is_pdf else _detect_image(data)

    if is_pdf:
        if len(data) > MAX_PDF_BYTES:
            raise UploadError("PDF is too large (max 20 MB)")
        mime, payload, ext = PDF_MIME, data, ".pdf"
    elif image_mime in IMAGE_MIMES:
        if len(data) > MAX_IMAGE_BYTES:
            raise UploadError("image is too large (max 10 MB)")
        payload, mime = _encode_image(data)
        ext = ".jpg"
    else:
        raise UploadError("only JPEG, PNG, WebP images and PDF documents are accepted")

    if declared and declared not in {*IMAGE_MIMES, PDF_MIME, "application/octet-stream"}:
        # Browsers sometimes send an empty or generic type; a conflicting type is refused.
        if declared != mime:
            raise UploadError("the declared file type does not match the file")

    doc_id = f"d_{uuid.uuid4().hex[:16]}"
    folder = UPLOAD_ROOT / uid
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{doc_id}{ext}"
    target.write_bytes(payload)

    return {
        "id": doc_id,
        "category": category,
        "original_name": _safe_name(filename),
        "mime": mime,
        "size_bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "document_date": document_date or None,
        "event_date": event_date or None,
        "event_id": None,
        "notes": str(notes or "")[:500],
        "local_ref": _relative(target),
        "created_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(timespec="seconds"),
        "label_fr": str(label_fr or "")[:120],
        "kind": "document" if mime == PDF_MIME else "photo",
    }


def delete_file(local_ref: str) -> bool:
    try:
        p = resolve_media(local_ref)
    except UploadError:
        return False
    if p.exists() and p.is_file():
        p.unlink()
        return True
    return False
