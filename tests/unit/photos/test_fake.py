import io

import pytest
from PIL import Image

from mealplanner.photos.fake import FakePhotoSource, make_sample_image
from mealplanner.photos.source import FoundPhoto, PhotoLookupError


def test_scripted_order_errors_and_recorded_names() -> None:
    found = FoundPhoto(data=b"x", url="https://upload.wikimedia.org/a.jpg")
    fake = FakePhotoSource([found, None, PhotoLookupError("boom")])
    assert fake.find("Soup") is found
    assert fake.find("Stew") is None
    with pytest.raises(PhotoLookupError):
        fake.find("Curry")
    assert fake.asked == ["Soup", "Stew", "Curry"]


def test_exhausted_script_is_an_error() -> None:
    fake = FakePhotoSource([])
    with pytest.raises(AssertionError):
        fake.find("Soup")


def test_make_sample_image_sizes() -> None:
    img = Image.open(io.BytesIO(make_sample_image(120, 80, (10, 200, 30))))
    assert img.size == (120, 80)
    assert img.format == "PNG"
    assert img.convert("RGB").getpixel((5, 5)) == (10, 200, 30)
