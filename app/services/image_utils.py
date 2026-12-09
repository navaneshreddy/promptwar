"""Safe image upload validation, magic-byte inspection, EXIF stripping, and resizing."""

import base64
import binascii
from io import BytesIO
from PIL import Image, ImageOps, UnidentifiedImageError


ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


class ImageValidationError(ValueError):
    """Raised when an uploaded image fails security or format validation."""


def _detect_magic_format(raw: bytes) -> str | None:
    """Verify magic bytes for JPEG, PNG, or WEBP."""
    if len(raw) < 12:
        return None
    if raw[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "WEBP"
    return None


def decode_and_sanitize_image(
    image_base64: str,
    max_bytes: int = 2 * 1024 * 1024,
    max_dimension: int = 768,
) -> tuple[bytes, str, str]:
    """Decode base64/data-URL image, verify magic bytes & size, strip metadata, resize, and re-encode.

    Returns:
        (sanitized_jpeg_bytes, mime_type, data_url)
    """
    payload = image_base64.strip()
    if payload.startswith("data:"):
        header, _, b64_part = payload.partition(",")
        if ";base64" not in header.lower() or not b64_part:
            raise ImageValidationError("Invalid image data URL format")
        payload = b64_part

    # Quick pre-decode upper bound check (~4/3 expansion of base64)
    if len(payload) > int(max_bytes * 1.45) + 64:
        raise ImageValidationError("Image exceeds maximum allowed size of 2 MB")

    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageValidationError("Malformed base64 image payload") from exc

    if not raw or len(raw) > max_bytes:
        raise ImageValidationError("Image exceeds maximum allowed size of 2 MB")

    magic_fmt = _detect_magic_format(raw)
    if magic_fmt not in ALLOWED_FORMATS:
        raise ImageValidationError("Unsupported file signature; only JPEG, PNG, and WEBP are allowed")

    try:
        with Image.open(BytesIO(raw)) as img:
            img.verify()
        with Image.open(BytesIO(raw)) as img:
            if img.format not in ALLOWED_FORMATS:
                raise ImageValidationError("Unsupported image format")
            # Normalize orientation and convert to RGB (drops alpha/EXIF safely)
            normalized = ImageOps.exif_transpose(img).convert("RGB")
            normalized.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            out_buf = BytesIO()
            normalized.save(out_buf, format="JPEG", quality=82, optimize=True)
            clean_bytes = out_buf.getvalue()
    except ImageValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError("Corrupted or invalid image file") from exc

    encoded = base64.b64encode(clean_bytes).decode("ascii")
    data_url = f"data:image/jpeg;base64,{encoded}"
    return clean_bytes, "image/jpeg", data_url
