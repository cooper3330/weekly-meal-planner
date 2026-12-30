"""The photo source boundary and its Wikimedia Commons client (ADR 0033, Decisions 2, 3 and 5).

`open_url` is the only thing here that touches the network, and tests always inject a fake.
"""

import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, BinaryIO, Protocol
from urllib.parse import quote, urlsplit

USER_AGENT = (
    "weekly-meal-planner/0.1 "
    "(personal single-user app; https://github.com/cooper3330/weekly-meal-planner)"
)
SEARCH_HOST = "commons.wikimedia.org"
IMAGE_HOST = "upload.wikimedia.org"
ALLOWED_HOSTS = frozenset({SEARCH_HOST, IMAGE_HOST})
SEARCH_URL = f"https://{SEARCH_HOST}/w/api.php"
USABLE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp"})
PAUSE_S = 1.0
TIMEOUT_S = 8.0
MAX_DOWNLOAD_BYTES = 5 * 1024 * 1024
MAX_SEARCH_BYTES = 1024 * 1024


class PhotoLookupError(Exception):
    """A lookup failed: error, timeout, bad status, malformed answer or a host off the allowlist."""


@dataclass(frozen=True)
class FoundPhoto:
    data: bytes
    url: str


class PhotoSource(Protocol):
    def find(self, dish_name: str) -> FoundPhoto | None: ...


class _Reader(Protocol):
    def read(self, n: int = -1, /) -> bytes: ...


OpenUrl = Callable[[str, dict[str, str], float], tuple[int, str, _Reader]]

# One request in flight at a time, across all instances and threads (AC-21).
_lock = threading.Lock()
_last_end: float | None = None


def _reset_for_tests() -> None:
    global _last_end
    _last_end = None


def _host_ok(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname in ALLOWED_HOSTS


class _AllowlistRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not _host_ok(newurl):
            raise PhotoLookupError("redirect to a host that is not allowed")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _default_open_url(url: str, headers: dict[str, str], timeout: float) -> tuple[int, str, Any]:
    opener = urllib.request.build_opener(_AllowlistRedirectHandler())
    request = urllib.request.Request(url, headers=headers)
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as err:
        return err.code, err.geturl() or url, err
    return response.status, response.geturl(), response


class CommonsPhotoSource:
    def __init__(
        self,
        *,
        open_url: OpenUrl = _default_open_url,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._open_url = open_url
        self._sleep = sleep
        self._monotonic = monotonic

    def find(self, dish_name: str) -> FoundPhoto | None:
        query = (
            "action=query&format=json&formatversion=2"
            "&generator=search&gsrnamespace=6&gsrlimit=5"
            f"&gsrsearch={quote(f'{dish_name} filetype:bitmap', safe='')}"
            "&prop=imageinfo&iiprop=url%7Cmime&iiurlwidth=1024"
        )
        body = self._get(f"{SEARCH_URL}?{query}", MAX_SEARCH_BYTES)
        if body is None:
            raise PhotoLookupError("search answer is too large")
        thumburl = self._pick(body)
        if thumburl is None:
            return None
        data = self._get(thumburl, MAX_DOWNLOAD_BYTES)
        if data is None:
            return None
        return FoundPhoto(data=data, url=thumburl)

    def _pick(self, body: bytes) -> str | None:
        try:
            doc = json.loads(body)
        except ValueError as err:
            raise PhotoLookupError("search answer is not JSON") from err
        pages = _pages(doc)
        candidates: list[tuple[int, str]] = []
        off_host = False
        for page in pages:
            info = _first_imageinfo(page)
            if info is None or info.get("mime") not in USABLE_MIMES:
                continue
            thumburl, index = info.get("thumburl"), page.get("index")
            if not isinstance(thumburl, str) or not isinstance(index, int):
                raise PhotoLookupError("search answer has an unexpected shape")
            if _host_ok(thumburl) and urlsplit(thumburl).hostname == IMAGE_HOST:
                candidates.append((index, thumburl))
            else:
                off_host = True
        if candidates:
            return min(candidates)[1]
        if off_host:
            raise PhotoLookupError("the only usable result is on a host that is not allowed")
        return None

    def _get(self, url: str, limit: int) -> bytes | None:
        """One polite GET. Returns None only when the body is over `limit`."""
        global _last_end
        with _lock:
            if _last_end is not None:
                wait = PAUSE_S - (self._monotonic() - _last_end)
                if wait > 0:
                    self._sleep(wait)
            try:
                return self._fetch(url, limit)
            except PhotoLookupError:
                raise
            except (OSError, TimeoutError, http.client.HTTPException) as err:
                # URLError, timeouts, resets, and cut or malformed responses
                raise PhotoLookupError(f"request failed: {type(err).__name__}") from err
            finally:
                _last_end = self._monotonic()

    def _fetch(self, url: str, limit: int) -> bytes | None:
        status, final_url, reader = self._open_url(url, {"User-Agent": USER_AGENT}, TIMEOUT_S)
        try:
            if status != 200:
                raise PhotoLookupError(f"HTTP status {status}")
            if not _host_ok(final_url):
                raise PhotoLookupError("final URL is not on an allowed host")
            return _read_limited(reader, limit)
        finally:
            close = getattr(reader, "close", None)
            if close:
                close()


def _pages(doc: object) -> list[Any]:
    """The `query.pages` list, `[]` when the answer has none, an error for any odd shape."""
    if not isinstance(doc, dict):
        raise PhotoLookupError("search answer has an unexpected shape")
    query = doc.get("query")
    if query is None:
        return []
    if not isinstance(query, dict):
        raise PhotoLookupError("search answer has an unexpected shape")
    pages = query.get("pages")
    if pages is None:
        return []
    if not isinstance(pages, list):
        raise PhotoLookupError("search answer has an unexpected shape")
    return pages


def _first_imageinfo(page: object) -> dict[str, Any] | None:
    if not isinstance(page, dict):
        return None
    info = page.get("imageinfo")
    if isinstance(info, list) and info and isinstance(info[0], dict):
        return info[0]
    return None


def _read_limited(reader: _Reader | BinaryIO, limit: int) -> bytes | None:
    data = reader.read(limit + 1)
    return None if len(data) > limit else data
