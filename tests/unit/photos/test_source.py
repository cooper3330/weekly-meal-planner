import http.client
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from mealplanner.photos import source as src
from mealplanner.photos.source import CommonsPhotoSource, PhotoLookupError

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "photos"
SEARCH = (FIXTURES / "commons_search.json").read_bytes()
EMPTY = (FIXTURES / "commons_empty.json").read_bytes()
UA = "weekly-meal-planner/0.1 (personal single-user app; https://github.com/cooper3330/weekly-meal-planner)"
PNG_URL = "https://upload.wikimedia.org/wikipedia/commons/thumb/c/cc/Lentil_soup.png/1024px-Lentil_soup.png"
IMAGE = b"\x89PNG-fake-image-bytes"


class ReadFails:
    """A body whose read() raises, as a connection cut mid-body does."""

    def __init__(self, error: BaseException) -> None:
        self.error = error


class Reader:
    def __init__(self, body: Any) -> None:
        self.body = body
        self.pos = 0
        self.max_requested = 0

    def read(self, n: int = -1) -> bytes:
        if isinstance(self.body, ReadFails):
            raise self.body.error
        self.max_requested = max(self.max_requested, n)
        end = len(self.body) if n < 0 else self.pos + n
        chunk: bytes = self.body[self.pos : end]
        self.pos += len(chunk)
        return chunk


class Opener:
    """A fake open_url. `responses` is a list of (status, final_url or None, body or Exception)."""

    def __init__(self, responses: list[tuple[int, str | None, Any]]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict[str, str], float]] = []
        self.readers: list[Reader] = []

    def __call__(self, url: str, headers: dict[str, str], timeout: float) -> Any:
        self.calls.append((url, dict(headers), timeout))
        status, final_url, body = self.responses.pop(0)
        if isinstance(body, BaseException):
            raise body
        reader = Reader(body)
        self.readers.append(reader)
        return status, final_url or url, reader


def make(
    responses: list[tuple[int, str | None, Any]],
) -> tuple[CommonsPhotoSource, Opener, list[float]]:
    opener = Opener(responses)
    sleeps: list[float] = []
    source = CommonsPhotoSource(open_url=opener, sleep=sleeps.append, monotonic=lambda: 1000.0)
    return source, opener, sleeps


def ok_pair() -> list[tuple[int, str | None, Any]]:
    return [(200, None, SEARCH), (200, None, IMAGE)]


@pytest.fixture(autouse=True)
def fresh_state() -> Iterator[None]:
    src._reset_for_tests()
    yield
    src._reset_for_tests()


def test_search_request_shape() -> None:
    source, opener, _ = make(ok_pair())
    source.find("Lentil soup & rice")
    url = opener.calls[0][0]
    parts = urlsplit(url)
    assert (
        f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://commons.wikimedia.org/w/api.php"
    )
    assert parse_qs(parts.query) == {
        "action": ["query"],
        "format": ["json"],
        "formatversion": ["2"],
        "generator": ["search"],
        "gsrnamespace": ["6"],
        "gsrlimit": ["5"],
        "gsrsearch": ["Lentil soup & rice filetype:bitmap"],
        "prop": ["imageinfo"],
        "iiprop": ["url|mime"],
        "iiurlwidth": ["1024"],
    }
    assert " " not in url  # the dish name is URL-encoded
    assert "&rice" not in url
    assert set(opener.calls[0][1]) == {"User-Agent"}
    assert opener.calls[0][2] == src.TIMEOUT_S == 8.0


def test_user_agent_on_every_request() -> None:
    source, opener, _ = make(ok_pair())
    source.find("Lentil soup")
    assert len(opener.calls) == 2
    for _, headers, _ in opener.calls:
        assert headers["User-Agent"] == UA


def test_picks_lowest_index_usable_result() -> None:
    source, opener, _ = make(ok_pair())
    found = source.find("Lentil soup")
    assert found is not None
    assert opener.calls[1][0] == PNG_URL  # index 4 beats index 5; svg, tiff, off-host skipped
    assert found.data == IMAGE
    assert found.url == PNG_URL


@pytest.mark.parametrize(
    "body",
    [
        EMPTY,
        b'{"query": {}}',
        b'{"query": {"pages": []}}',
        json.dumps(
            {
                "query": {
                    "pages": [
                        {
                            "index": 1,
                            "imageinfo": [{"mime": "image/svg+xml", "thumburl": PNG_URL}],
                        },
                        {"index": 2, "imageinfo": []},
                    ]
                }
            }
        ).encode(),
    ],
)
def test_no_result_returns_none(body: bytes) -> None:
    source, opener, _ = make([(200, None, body)])
    assert source.find("Nothing") is None
    assert len(opener.calls) == 1  # nothing downloaded


@pytest.mark.parametrize(
    "responses",
    [
        [(429, None, b"")],
        [(500, None, b"")],
        [(404, None, b"")],
        [(200, None, SEARCH), (503, None, b"")],
        [(200, None, TimeoutError("slow"))],
        [(200, None, http.client.BadStatusLine("junk"))],
        [(200, None, SEARCH), (200, None, http.client.LineTooLong("status line"))],
        [(200, None, ReadFails(http.client.IncompleteRead(b"par", 10)))],
        [(200, None, SEARCH), (200, None, ReadFails(http.client.IncompleteRead(b"par", 10)))],
        [(200, None, ConnectionError("down"))],
        [(200, None, SEARCH), (200, None, TimeoutError("slow"))],
        [(200, None, b"<html>not json</html>")],
        [(200, None, b'{"query": {"pages": {"a": 1}}}')],
        [
            (
                200,
                None,
                json.dumps(
                    {
                        "query": {
                            "pages": [
                                {"index": 1, "imageinfo": [{"mime": "image/png", "thumburl": 5}]}
                            ]
                        }
                    }
                ).encode(),
            )
        ],
        [(200, None, b"[1, 2]")],
    ],
)
def test_errors_raise(responses: list[tuple[int, str | None, Any]]) -> None:
    source, _, _ = make(responses)
    with pytest.raises(PhotoLookupError):
        source.find("Lentil soup")


def test_oversized_search_answer_raises_and_downloads_nothing() -> None:
    source, opener, _ = make([(200, None, b" " * (src.MAX_SEARCH_BYTES + 1))])
    with pytest.raises(PhotoLookupError):
        source.find("Lentil soup")
    assert len(opener.calls) == 1


def _only(thumburl: str) -> bytes:
    page = {"index": 1, "imageinfo": [{"mime": "image/jpeg", "thumburl": thumburl}]}
    return json.dumps({"query": {"pages": [page]}}).encode()


@pytest.mark.parametrize(
    "thumburl",
    [
        "https://example.org/x.jpg",
        "http://upload.wikimedia.org/x.jpg",
        "https://upload.wikimedia.org.evil.com/x.jpg",
    ],
)
def test_host_allowlist_thumburl(thumburl: str) -> None:
    source, opener, _ = make([(200, None, _only(thumburl))])
    with pytest.raises(PhotoLookupError):
        source.find("Soup")
    assert len(opener.calls) == 1


def test_host_allowlist_redirect_off_host() -> None:
    source, opener, _ = make([(200, None, SEARCH), (200, "https://evil.example.com/x.png", IMAGE)])
    with pytest.raises(PhotoLookupError):
        source.find("Soup")
    assert opener.readers[-1].pos == 0  # no byte of the download was read


def test_host_allowlist_search_redirect_off_host() -> None:
    source, opener, _ = make([(200, "http://commons.wikimedia.org/w/api.php", SEARCH)])
    with pytest.raises(PhotoLookupError):
        source.find("Soup")
    assert opener.readers[0].pos == 0


def test_oversized_download_returns_none() -> None:
    big = b"x" * (src.MAX_DOWNLOAD_BYTES + 5000)
    source, opener, _ = make([(200, None, SEARCH), (200, None, big)])
    assert source.find("Soup") is None
    reader = opener.readers[-1]
    assert reader.pos <= src.MAX_DOWNLOAD_BYTES + 1
    assert reader.max_requested <= src.MAX_DOWNLOAD_BYTES + 1


def test_pause_between_requests() -> None:
    now = [100.0]
    log: list[tuple[str, float]] = []

    def monotonic() -> float:
        return now[0]

    def sleep(s: float) -> None:
        log.append(("sleep", s))
        now[0] += s

    def open_url(url: str, headers: dict[str, str], timeout: float) -> Any:
        log.append(("start", now[0]))
        body = SEARCH if "api.php" in url else IMAGE
        now[0] += 0.4  # the request takes 0.4 s
        return 200, url, Reader(body)

    source = CommonsPhotoSource(open_url=open_url, sleep=sleep, monotonic=monotonic)
    source.find("a")
    source.find("b")
    assert log[0][0] == "start"  # the first request of the process does not sleep
    starts = [v for k, v in log if k == "start"]
    assert len(starts) == 4
    ends = [s + 0.4 for s in starts]
    for end, nxt in zip(ends, starts[1:], strict=False):
        assert nxt - end >= src.PAUSE_S - 1e-9


def test_one_request_at_a_time() -> None:
    state = {"now": 0, "max": 0}
    guard = threading.Lock()

    def open_url(url: str, headers: dict[str, str], timeout: float) -> Any:
        with guard:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.02)
        with guard:
            state["now"] -= 1
        return 200, url, Reader(SEARCH if "api.php" in url else IMAGE)

    def worker() -> None:
        s = CommonsPhotoSource(open_url=open_url, sleep=lambda _s: None, monotonic=time.monotonic)
        s.find("Soup")

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert state["max"] == 1


def test_default_opener_never_used_in_tests() -> None:
    CommonsPhotoSource()  # constructing makes no request
    with pytest.raises(RuntimeError, match="must not use the network"):
        CommonsPhotoSource(sleep=lambda _s: None).find("Soup")


def test_default_opener_refuses_off_allowlist_redirect() -> None:
    import urllib.request

    handler = src._AllowlistRedirectHandler()
    req = urllib.request.Request("https://commons.wikimedia.org/w/api.php")
    with pytest.raises(PhotoLookupError):
        handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example.com/x")
    ok = handler.redirect_request(req, None, 302, "Found", {}, "https://upload.wikimedia.org/x.png")
    assert ok is not None
