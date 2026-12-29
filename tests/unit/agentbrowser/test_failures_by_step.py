from agentbrowser.driver import _Recorder


def _request(url: str, *, external: bool = False, status: int | None = 200) -> dict[str, object]:
    return {
        "url": url,
        "method": "GET",
        "status": status,
        "failed": False,
        "external": external,
    }


def test_console_and_request_failures_name_the_step_they_arrived_in() -> None:
    rec = _Recorder("http://127.0.0.1:8000")
    starts = [(0, 0, "step 1 (goto): ")]
    rec.console.append({"type": "error", "text": "boom", "url": ""})
    starts.append((len(rec.console), len(rec.requests), "step 2 (click): "))
    rec.requests.append(_request("http://evil.test/", external=True, status=None))
    rec.requests.append(_request("http://127.0.0.1:8000/x", status=500))
    assert rec.failures_by_step(starts) == [
        "step 1 (goto): console error: boom",
        "step 2 (click): external request (aborted): GET http://evil.test/",
        "step 2 (click): request failed: GET http://127.0.0.1:8000/x -> 500",
    ]


def test_entries_arriving_late_belong_to_the_last_step() -> None:
    rec = _Recorder("http://127.0.0.1:8000")
    starts = [(0, 0, "step 1 (goto): "), (0, 0, "step 2 (click): ")]
    rec.console.append({"type": "pageerror", "text": "late", "url": ""})
    assert rec.failures_by_step(starts) == ["step 2 (click): uncaught exception: late"]


def test_no_steps_and_no_entries_gives_no_failures() -> None:
    assert _Recorder("http://h").failures_by_step([]) == []


def _starts() -> list[tuple[int, int, str]]:
    return [(0, 0, "step 1 (click): "), (0, 0, "step 2 (click): ")]


def test_an_expected_status_on_its_step_is_not_a_failure() -> None:
    rec = _Recorder("http://127.0.0.1:8000")
    rec.requests.append(_request("http://127.0.0.1:8000/profile", status=400))
    assert rec.failures_by_step([(0, 0, "step 1 (click): ")], {0: 400}) == []


def test_other_statuses_on_the_same_step_still_fail() -> None:
    rec = _Recorder("http://127.0.0.1:8000")
    rec.requests.append(_request("http://127.0.0.1:8000/profile", status=400))
    rec.requests.append(_request("http://127.0.0.1:8000/x", status=500))
    assert rec.failures_by_step([(0, 0, "step 1 (click): ")], {0: 400}) == [
        "step 1 (click): request failed: GET http://127.0.0.1:8000/x -> 500"
    ]


def test_the_same_status_on_another_step_still_fails() -> None:
    rec = _Recorder("http://127.0.0.1:8000")
    starts = [(0, 0, "step 1 (click): ")]
    rec.requests.append(_request("http://127.0.0.1:8000/profile", status=400))
    starts.append((len(rec.console), len(rec.requests), "step 2 (click): "))
    rec.requests.append(_request("http://127.0.0.1:8000/profile", status=400))
    assert rec.failures_by_step(starts, {0: 400}) == [
        "step 2 (click): request failed: GET http://127.0.0.1:8000/profile -> 400"
    ]


def test_an_expected_status_that_never_arrives_fails() -> None:
    rec = _Recorder("http://127.0.0.1:8000")
    rec.requests.append(_request("http://127.0.0.1:8000/profile", status=200))
    assert rec.failures_by_step([(0, 0, "step 1 (click): ")], {0: 400}) == [
        "step 1 (click): expected a 400 response but none arrived"
    ]


def test_a_failed_request_is_not_excused_by_an_expected_status() -> None:
    rec = _Recorder("http://127.0.0.1:8000")
    record = _request("http://127.0.0.1:8000/profile", status=400)
    record["failed"] = True
    record["error"] = "net::ERR_ABORTED"
    rec.requests.append(record)
    out = rec.failures_by_step([(0, 0, "step 1 (click): ")], {0: 400})
    assert (
        "step 1 (click): request failed: GET http://127.0.0.1:8000/profile: net::ERR_ABORTED" in out
    )


def test_an_external_request_is_not_excused_by_an_expected_status() -> None:
    rec = _Recorder("http://127.0.0.1:8000")
    rec.requests.append(_request("http://evil.test/", external=True, status=400))
    out = rec.failures_by_step([(0, 0, "step 1 (click): ")], {0: 400})
    assert "step 1 (click): external request (aborted): GET http://evil.test/" in out
