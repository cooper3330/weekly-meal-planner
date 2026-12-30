import io
import struct

from PIL import Image

from mealplanner.photos.image import MAX_WIDTH, prepare_photo


def _encode(img: Image.Image, fmt: str, **kw: object) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kw)
    return buf.getvalue()


def test_downscales_wide_image() -> None:
    raw = _encode(Image.new("RGB", (2000, 1000), (200, 10, 10)), "PNG")
    out = prepare_photo(raw)
    assert out is not None
    assert (out.width, out.height) == (MAX_WIDTH, 400)
    assert Image.open(io.BytesIO(out.jpeg)).size == (800, 400)


def test_no_upscale() -> None:
    out = prepare_photo(_encode(Image.new("RGB", (500, 300)), "PNG"))
    assert out is not None
    assert (out.width, out.height) == (500, 300)


def test_converts_modes() -> None:
    for mode in ("RGBA", "P", "L"):
        out = prepare_photo(_encode(Image.new(mode, (40, 30)), "PNG"))
        assert out is not None, mode
        assert Image.open(io.BytesIO(out.jpeg)).mode == "RGB"


def test_strips_metadata() -> None:
    img = Image.new("RGB", (40, 30))
    exif = Image.Exif()
    exif[0x010F] = "Camera Maker"
    raw = _encode(img, "JPEG", exif=exif.tobytes(), icc_profile=b"x" * 10)
    assert len(Image.open(io.BytesIO(raw)).getexif()) > 0
    out = prepare_photo(raw)
    assert out is not None
    result = Image.open(io.BytesIO(out.jpeg))
    assert len(result.getexif()) == 0
    assert "icc_profile" not in result.info


def test_refuses_other_formats_and_junk() -> None:
    gif = _encode(Image.new("P", (10, 10)), "GIF")
    bmp = _encode(Image.new("RGB", (10, 10)), "BMP")
    for raw in (gif, bmp, b"", b"\x00\x01random junk bytes" * 20):
        assert prepare_photo(raw) is None


def test_refuses_decompression_bomb() -> None:
    # A PNG whose header declares 10000 x 10000 (100 million pixels) with no real pixel data.
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(kind: bytes, body: bytes) -> bytes:
        import zlib

        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    ihdr = struct.pack(">IIBBBBB", 10000, 10000, 8, 2, 0, 0, 0)
    raw = sig + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")
    assert prepare_photo(raw) is None


def test_output_is_jpeg() -> None:
    out = prepare_photo(_encode(Image.new("RGB", (30, 30)), "PNG"))
    assert out is not None
    assert out.jpeg[:3] == b"\xff\xd8\xff"
