"""Turn any downloaded image into a JPEG at most 800 px wide (ADR 0033, Decision 4)."""

import io
import warnings
from dataclasses import dataclass

from PIL import Image

MAX_PIXELS = 40_000_000
MAX_WIDTH = 800
JPEG_QUALITY = 80
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP")


@dataclass(frozen=True)
class PreparedPhoto:
    jpeg: bytes
    width: int
    height: int


def prepare_photo(raw: bytes) -> PreparedPhoto | None:
    """Re-encode `raw` as a metadata-free JPEG no wider than MAX_WIDTH, or None if refused."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            previous = Image.MAX_IMAGE_PIXELS
            Image.MAX_IMAGE_PIXELS = MAX_PIXELS
            try:
                with Image.open(io.BytesIO(raw), formats=ALLOWED_FORMATS) as img:
                    if img.width * img.height > MAX_PIXELS:
                        return None
                    rgb = img.convert("RGB")
            finally:
                Image.MAX_IMAGE_PIXELS = previous
        if rgb.width > MAX_WIDTH:
            height = max(1, round(rgb.height * MAX_WIDTH / rgb.width))
            rgb = rgb.resize((MAX_WIDTH, height), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        rgb.save(out, format="JPEG", quality=JPEG_QUALITY)
        return PreparedPhoto(jpeg=out.getvalue(), width=rgb.width, height=rgb.height)
    except Exception:  # Pillow raises many types for bad input; all mean "no photo"
        return None
