"""The fetch: zip reading, the allowlist, dedup and the HTTP layer. No network: HTTP goes
through `httpx2.MockTransport`."""

import asyncio
import io
import json
import random
import re
import zipfile
from collections import Counter
from typing import Any

import httpx2
import pytest
from typer.testing import CliRunner

from breakeven_mvp.ingest.epoch import ROW_FIELDS, EpochRow
from breakeven_mvp.ingest.fetch import (
    CSV_MEMBER,
    CSV_URL,
    LOG_URL,
    FetchError,
    RetryPolicy,
    app,
    extract_run,
    fetch_all,
    keep_newest,
    retry_after,
    to_jsonl,
)

SECRET = "SECRET-TASK-TEXT"


def _sample(task_id: str, **changes: Any) -> dict[str, Any]:
    """A summaries.json entry carrying the text fields the allowlist must drop."""
    sample: dict[str, Any] = {
        "id": task_id,
        "epoch": 1,
        "uuid": "u",
        "input": SECRET,
        "target": SECRET,
        "metadata": {"patch": SECRET, "hints_text": SECRET},
        "scores": {
            "swe_bench_scorer": {
                "value": "C",
                "explanation": SECRET,
                "history": [SECRET],
                "metadata": {"model_patch": SECRET, "test_results": SECRET},
            }
        },
        "model_usage": {
            "anthropic/claude-opus-4-7": {
                "input_tokens": 1,
                "output_tokens": 2,
                "total_tokens": 3,
                "total_cost": 0.5,
            }
        },
        "started_at": "2026-04-20T14:00:00",
        "completed_at": "2026-04-20T14:10:00",
        "limit": "token",
    }
    return sample | changes


def _header(effort: str | None = "max") -> dict[str, Any]:
    config = {"reasoning_effort": effort} if effort else {}
    return {
        "eval": {"model": "anthropic/claude-opus-4-7", "task": "swe_bench_verified", "x": SECRET},
        "plan": {"config": config},
    }


def _log_bytes(
    method: int, samples: list[dict[str, Any]], header: dict[str, Any], *, padding: int = 0
) -> bytes:
    """A `.eval`-shaped zip. `padding` adds that many incompressible sample bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=method) as z:
        z.writestr("samples/0_padding.json", random.Random(0).randbytes(padding))
        z.writestr("header.json", json.dumps(header))
        z.writestr("summaries.json", json.dumps(samples))
        z.writestr("samples/a_epoch_1.json", SECRET)
    return buffer.getvalue()


def _log(method: int, samples: list[dict[str, Any]], header: dict[str, Any]) -> zipfile.ZipFile:
    log = zipfile.ZipFile(io.BytesIO(_log_bytes(method, samples, header)))
    assert {info.compress_type for info in log.infolist()} == {method}
    return log


@pytest.mark.parametrize(
    "method", [zipfile.ZIP_ZSTANDARD, zipfile.ZIP_DEFLATED], ids=["zstd-93", "deflate-8"]
)
def test_both_compression_methods_extract_the_same_rows(method: int) -> None:
    rows, newest = extract_run(_log(method, [_sample("a")], _header()), "run1")
    assert rows == [
        {
            "run_id": "run1",
            "model": "anthropic/claude-opus-4-7",
            "effort": "max",
            "harness": "swe_bench_verified",
            "task_id": "a",
            "trial": 0,
            "score": "C",
            "error": False,
            "usage": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
        }
    ]
    assert newest == "2026-04-20T14:10:00"


def test_only_allowlisted_fields_leave_the_fetch() -> None:
    rows, _ = extract_run(_log(zipfile.ZIP_DEFLATED, [_sample("a")], _header()), "run1")
    text = to_jsonl(rows)
    assert SECRET not in text
    assert "total_cost" not in text
    for row in rows:
        assert row.keys() == ROW_FIELDS
        EpochRow.model_validate(row)


def test_sample_with_no_scorer_key_is_unscored() -> None:
    errored = _sample("a", scores={}, error="RateLimitError: " + SECRET)
    [row], _ = extract_run(_log(zipfile.ZIP_DEFLATED, [errored], _header()), "run1")
    assert row["score"] is None
    assert row["error"] is True
    assert SECRET not in to_jsonl([row])


def test_absent_effort_means_default() -> None:
    [row], _ = extract_run(_log(zipfile.ZIP_DEFLATED, [_sample("a")], _header(None)), "run1")
    assert row["effort"] == "default"


def test_more_than_one_model_in_usage_stops_the_fetch() -> None:
    usage = {"a/m": {"total_tokens": 1}, "b/m": {"total_tokens": 1}}
    with pytest.raises(FetchError, match="one model"):
        extract_run(_log(zipfile.ZIP_DEFLATED, [_sample("a", model_usage=usage)], _header()), "r")


def test_keep_newest_dates_runs_by_their_samples() -> None:
    old = extract_run(_log(zipfile.ZIP_DEFLATED, [_sample("a")], _header()), "old")
    newer = _sample("a", completed_at="2026-05-01T00:00:00")
    new = extract_run(_log(zipfile.ZIP_DEFLATED, [newer], _header()), "new")
    assert [row["run_id"] for row in keep_newest([new, old])] == ["new"]
    assert [row["run_id"] for row in keep_newest([old, new])] == ["new"]


# The HTTP layer, over a mock transport.

METHODS = pytest.mark.parametrize(
    "method", [zipfile.ZIP_ZSTANDARD, zipfile.ZIP_DEFLATED], ids=["zstd-93", "deflate-8"]
)


def _inventory(run_ids: list[str]) -> bytes:
    lines = ["id,Logs", *(f"{run_id},{LOG_URL.format(run_id)}" for run_id in run_ids)]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(CSV_MEMBER, "\n".join(lines) + "\n")
    return buffer.getvalue()


class Server:
    """Serves the inventory and logs with range support; counts and spies on requests."""

    def __init__(self, logs: dict[str, bytes]) -> None:
        self.files = {CSV_URL: _inventory(sorted(logs))}
        self.files |= {LOG_URL.format(run_id): data for run_id, data in logs.items()}
        self.calls: Counter[str] = Counter()
        self.faults: dict[str, list[httpx2.Response | Exception]] = {}
        self.served: list[tuple[str, int, int]] = []
        self.active = self.peak = 0

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.calls[url] += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(0)  # let other requests in while this one is open
            if self.faults.get(url):
                fault = self.faults[url].pop(0)
                if isinstance(fault, Exception):
                    raise fault
                return fault
            if url not in self.files:
                return httpx2.Response(404)
            return self._respond(url, request.headers.get("Range"))
        finally:
            self.active -= 1

    def _respond(self, url: str, span: str | None) -> httpx2.Response:
        data = self.files[url]
        if span is None:
            return httpx2.Response(200, content=data)
        found = re.fullmatch(r"bytes=(\d*)-(\d*)", span)
        assert found, span
        first, last = found.groups()
        if not first:
            start, stop = max(0, len(data) - int(last)), len(data)
        else:
            start, stop = int(first), min(len(data), int(last) + 1)
        self.served.append((url, start, stop))
        headers = {"Content-Range": f"bytes {start}-{stop - 1}/{len(data)}"}
        return httpx2.Response(206, content=data[start:stop], headers=headers)


class FakeSleep:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


def _run(server: Server, run_ids: list[str], **kwargs: Any) -> Any:
    transport = httpx2.MockTransport(server)
    return asyncio.run(fetch_all(run_ids, transport=transport, **kwargs))


@METHODS
def test_range_reads_give_the_same_rows_as_the_whole_zip(method: int) -> None:
    samples = [_sample("a"), _sample("b", epoch=2)]
    data = _log_bytes(method, samples, _header(), padding=200_000)
    server = Server({"run1": data})
    _, [run], sources = _run(server, ["run1"], sleep=FakeSleep())
    assert run == extract_run(zipfile.ZipFile(io.BytesIO(data)), "run1")
    source = sources["run1"]
    assert source["zip_methods"] == [method]
    assert source["log_bytes"] == len(data)
    log_ranges = [(start, stop) for url, start, stop in server.served if url != CSV_URL]
    assert source["fetched_bytes"] == sum(stop - start for start, stop in log_ranges)
    assert source["fetched_bytes"] < len(data) // 2  # the padding member is never fetched


def test_zip64_logs_read_through_ranges() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for name, body in (("header.json", _header()), ("summaries.json", [_sample("a")])):
            with z.open(name, "w", force_zip64=True) as member:
                member.write(json.dumps(body).encode())
    data = buffer.getvalue()
    _, [run], _ = _run(Server({"run1": data}), ["run1"], sleep=FakeSleep())
    assert run == extract_run(zipfile.ZipFile(io.BytesIO(data)), "run1")


def test_retries_then_succeeds() -> None:
    server = Server({"run1": _log_bytes(zipfile.ZIP_DEFLATED, [_sample("a")], _header())})
    server.faults[LOG_URL.format("run1")] = [
        httpx2.Response(503),
        httpx2.ReadError("reset"),
        httpx2.ConnectTimeout("slow"),
    ]
    sleep = FakeSleep()
    _, [(rows, _)], _ = _run(server, ["run1"], sleep=sleep)
    assert [row["task_id"] for row in rows] == ["a"]
    assert len(sleep.waits) == 3
    assert all(0 <= wait <= RetryPolicy().max_delay for wait in sleep.waits)


def test_retry_after_is_honoured() -> None:
    server = Server({"run1": _log_bytes(zipfile.ZIP_DEFLATED, [_sample("a")], _header())})
    server.faults[CSV_URL] = [httpx2.Response(429, headers={"Retry-After": "7"})]
    sleep = FakeSleep()
    _run(server, ["run1"], sleep=sleep)
    assert sleep.waits == [7.0]
    assert server.calls[CSV_URL] == 2


def test_retry_after_is_capped_at_the_maximum_delay() -> None:
    server = Server({"run1": _log_bytes(zipfile.ZIP_DEFLATED, [_sample("a")], _header())})
    server.faults[CSV_URL] = [httpx2.Response(503, headers={"Retry-After": "3600"})]
    sleep = FakeSleep()
    _run(server, ["run1"], sleep=sleep)
    assert sleep.waits == [RetryPolicy().max_delay]


def test_retry_after_parses_seconds_and_dates() -> None:
    assert retry_after("12") == 12.0
    assert retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0  # in the past
    assert retry_after(None) is None
    assert retry_after("soon") is None


@pytest.mark.parametrize("status", [403, 404])
def test_client_errors_fail_fast_with_run_and_url(status: int) -> None:
    server = Server({"run1": b""})
    url = LOG_URL.format("run1")
    server.faults[url] = [httpx2.Response(status)]
    sleep = FakeSleep()
    with pytest.raises(ExceptionGroup) as raised:
        _run(server, ["run1"], sleep=sleep)
    [error] = raised.value.exceptions
    assert isinstance(error, FetchError)
    assert "run1" in str(error)
    assert url in str(error)
    assert str(status) in str(error)
    assert server.calls[url] == 1
    assert sleep.waits == []


def test_retries_stop_at_the_maximum_attempts() -> None:
    server = Server({"run1": b""})
    server.faults[CSV_URL] = [httpx2.Response(500)] * 10
    sleep = FakeSleep()
    policy = RetryPolicy(max_attempts=3)
    with pytest.raises(FetchError, match="after 3 attempts"):
        _run(server, ["run1"], sleep=sleep, policy=policy)
    assert server.calls[CSV_URL] == 3
    assert len(sleep.waits) == 2


def test_backoff_grows_and_is_capped() -> None:
    policy = RetryPolicy(base_delay=1.0, max_delay=5.0)
    rng = random.Random(1)
    for failures in range(1, 10):
        ceiling = min(5.0, 2.0 ** (failures - 1))
        assert all(0 <= policy.backoff(failures, rng) <= ceiling for _ in range(50))


@pytest.mark.parametrize("concurrency", [1, 2, 4])
def test_concurrency_cap_is_never_exceeded(concurrency: int) -> None:
    run_ids = [f"run{i}" for i in range(8)]
    logs = {
        run_id: _log_bytes(zipfile.ZIP_DEFLATED, [_sample(run_id)], _header(run_id))
        for run_id in run_ids
    }
    server = Server(logs)
    _, runs, _ = _run(server, run_ids, concurrency=concurrency, sleep=FakeSleep())
    assert server.peak == concurrency  # reached, so the runs did overlap, and never passed
    assert [rows[0]["run_id"] for rows, _ in runs] == run_ids


def test_output_does_not_depend_on_concurrency() -> None:
    run_ids = [f"run{i}" for i in range(5)]
    logs = {
        run_id: _log_bytes(zipfile.ZIP_ZSTANDARD, [_sample("a"), _sample("b")], _header(run_id))
        for run_id in run_ids
    }
    outputs = {
        to_jsonl(keep_newest(_run(Server(logs), run_ids, concurrency=c, sleep=FakeSleep())[1]))
        for c in (1, 3, 8)
    }
    assert len(outputs) == 1


def test_a_run_missing_from_the_inventory_stops_the_fetch() -> None:
    server = Server({"run1": b""})
    with pytest.raises(FetchError, match="run2 is not in"):
        _run(server, ["run2"], sleep=FakeSleep())


def test_cli_rejects_a_concurrency_below_one() -> None:
    result = CliRunner().invoke(app, ["--concurrency", "0"])
    assert result.exit_code == 2
    assert "concurrency" in result.output


def test_cli_help_lists_its_options() -> None:
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    # Typer forces styled help when GITHUB_ACTIONS or FORCE_COLOR is set, and the
    # styling splits option names, so compare the unstyled text.
    help_text = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    assert "--concurrency" in help_text
    assert "--out" in help_text
