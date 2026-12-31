"""The demo photo source: a flat-colour image per dish name, drawn in memory, no network."""

import hashlib

from mealplanner.photos.fake import make_sample_image
from mealplanner.photos.source import FoundPhoto


class DemoPhotoSource:
    """Answers every lookup with a 1024 x 640 image coloured from a hash of the dish name.

    The URL is a placeholder that is stored but never fetched.
    """

    def find(self, dish_name: str) -> FoundPhoto | None:
        digest = hashlib.sha256(dish_name.encode("utf-8")).digest()
        # Keep the channels mid-range so the colour is never near white or black.
        colour = (60 + digest[0] % 140, 60 + digest[1] % 140, 60 + digest[2] % 140)
        return FoundPhoto(data=make_sample_image(1024, 640, colour), url=f"demo:{dish_name}")
