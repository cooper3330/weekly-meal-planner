"""A scripted photo source for tests, and a flat-colour image maker (also for the demo source)."""

import io
from collections.abc import Sequence

from PIL import Image

from mealplanner.photos.source import FoundPhoto


class FakePhotoSource:
    """Each `find` call takes the next script item: a FoundPhoto, None, or an exception to raise."""

    def __init__(self, script: Sequence[FoundPhoto | BaseException | None]) -> None:
        self._script = list(script)
        self.asked: list[str] = []

    def find(self, dish_name: str) -> FoundPhoto | None:
        self.asked.append(dish_name)
        if not self._script:
            raise AssertionError(f"FakePhotoSource script is exhausted (asked for {dish_name!r})")
        item = self._script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def make_sample_image(width: int, height: int, colour: tuple[int, int, int]) -> bytes:
    """A flat-colour PNG drawn in memory; no image file is committed anywhere."""
    buf = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buf, format="PNG")
    return buf.getvalue()
