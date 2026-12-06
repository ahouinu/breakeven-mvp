"""Build the committed Epoch fixture from Epoch's Inspect logs. Network; maintainers only.

Each `.eval` log is a zip. Only its tail, its central directory, `header.json` and
`summaries.json` are fetched, through async HTTP range requests (`httpx2`, the `fetch`
dependency group), so a multi-gigabyte log costs about a megabyte. The bytes land in memory
and the stdlib `zipfile` parses them there. Members are zstd (method 93) or deflate
(method 8) depending on the Inspect version; the stdlib reads both.

Licensing boundary (docs/PRD.md §3): the fixture is built from an allowlist. Prompts,
transcripts, patches, test output, score explanations and metadata never leave this module.

    uv run --group fetch python -m breakeven_mvp.ingest.fetch [--out data/epoch] [--concurrency 4]
"""

import asyncio
import csv
import datetime
import email.utils
import hashlib
import io
import json
import random
import re
import struct
import zipfile
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import httpx2
import typer

from breakeven_mvp.ingest.epoch import SCENARIO, USAGE_FIELDS, EpochRow

SCORER = "swe_bench_scorer"
LOG_URL = (
    "https://epoch-benchmarks-staging-public.s3.us-east-2.amazonaws.com/inspect_ai_logs/{}.eval"
)
CSV_URL = "https://epoch.ai/data/benchmark_data.zip"
CSV_MEMBER = f"{SCENARIO}.csv"

# The fixture configs, in docs/PRD.md §3 table order.
RUN_IDS = (
    "nCmGWWMBip2s9AVEZNYXDX",  # Claude Opus 4.7 (max)
    "dwRzFGTghYEy4HNZajJXoc",  # Gemini 3.5 Flash (high)
    "WUk3f44JhxtAJaSxi6gFZR",  # DeepSeek V4 Pro (max)
    "83hhDhcT9UUrZ2NiUbWSUU",  # Qwen 3.7 Max
    "i9HTMbAxcwsrTf2w2FuJ6N",  # GPT-5.4 (high)
    "KEdgiMmtJKHxgGiS82agYj",  # Claude Sonnet 4.6
    "C85Bnci9xVzq5jmt8zNnbw",  # GPT-5 (high)
    "FCCkMNVHcjLLUDeNFqTGRL",  # GPT-5 (medium)
)


class FetchError(Exception):
    """A log that does not have the shape the fixture relies on, or a request that failed."""


def _row(sample: Mapping[str, Any], config: Mapping[str, str]) -> dict[str, Any]:
    """One allowlisted fixture row from one `summaries.json` entry."""
    usage_by_model = sample.get("model_usage") or {}
    if len(usage_by_model) != 1:
        raise FetchError(
            f"{sample.get('id')}: expected one model in usage, saw {len(usage_by_model)}"
        )
    [usage] = usage_by_model.values()
    score = (sample.get("scores") or {}).get(SCORER)
    row = {
        **config,
        "task_id": str(sample["id"]),
        "trial": int(sample["epoch"]) - 1,  # Inspect epochs are 1-indexed
        "score": None if score is None else score["value"],
        "error": bool(sample.get("error")),
        "usage": {key: int(usage[key]) for key in sorted(USAGE_FIELDS & usage.keys())},
    }
    EpochRow.model_validate(row)  # the allowlist, enforced before anything is written
    return row


def extract_run(log: zipfile.ZipFile, run_id: str) -> tuple[list[dict[str, Any]], str]:
    """Allowlisted rows for one run, plus its newest per-sample timestamp (for dedup only)."""
    header = json.loads(log.read("header.json"))
    summaries = json.loads(log.read("summaries.json"))
    effort = header.get("plan", {}).get("config", {}).get("reasoning_effort")
    config = {
        "run_id": run_id,
        "model": str(header["eval"]["model"]),
        "effort": str(effort) if effort else "default",
        "harness": str(header["eval"]["task"]),
    }
    rows = [_row(sample, config) for sample in summaries]
    newest = max(
        (str(s.get("completed_at") or s.get("started_at") or "") for s in summaries), default=""
    )
    return rows, newest


def keep_newest(runs: Iterable[tuple[list[dict[str, Any]], str]]) -> list[dict[str, Any]]:
    """Merge runs, keeping only the newest run of each (model, effort, harness) config.

    Runs are dated by per-sample timestamps: some headers were re-assembled after the run.
    """
    best: dict[tuple[str, str, str], tuple[str, list[dict[str, Any]]]] = {}
    for rows, newest in runs:
        if not rows:
            continue
        key = (rows[0]["model"], rows[0]["effort"], rows[0]["harness"])
        if key not in best or newest > best[key][0]:
            best[key] = (newest, rows)
    merged = [row for _, rows in best.values() for row in rows]
    return sorted(
        merged, key=lambda r: (r["model"], r["effort"], r["harness"], r["task_id"], r["trial"])
    )


def to_jsonl(rows: Iterable[Mapping[str, Any]]) -> str:
    """Deterministic JSONL: sorted keys, compact separators, one row per line."""
    return "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows)


# Network layer. Everything above this line is offline and unchanged.

# Zip record sizes: end of central directory, zip64 locator and record, local file header.
EOCD, ZIP64_LOCATOR, ZIP64_EOCD, LOCAL_HEADER = 22, 20, 56, 30
# The last bytes of a log hold all three end records and the longest allowed archive comment.
TAIL_BYTES = zipfile.ZIP_MAX_COMMENT + EOCD + ZIP64_LOCATOR + ZIP64_EOCD
MEMBERS = ("header.json", "summaries.json")
CONTENT_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+)")
RETRY_ERRORS = (httpx2.TimeoutException, httpx2.NetworkError, httpx2.RemoteProtocolError)
TIMEOUT = httpx2.Timeout(60.0, connect=10.0)
DEFAULT_CONCURRENCY = 4


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff with full jitter. Jitter only shapes the waits, never the output."""

    max_attempts: int = 5
    base_delay: float = 0.5
    max_delay: float = 30.0

    def backoff(self, failures: int, rng: random.Random) -> float:
        return rng.uniform(0, min(self.max_delay, self.base_delay * 2 ** (failures - 1)))


def retry_after(value: str | None) -> float | None:
    """Seconds from a `Retry-After` header: a delay in seconds or an HTTP date."""
    if not value:
        return None
    if value.strip().isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except TypeError, ValueError:
        return None
    return max(0.0, (when - datetime.datetime.now(datetime.UTC)).total_seconds())


class Missing(Exception):
    """`zipfile` asked for bytes that have not been fetched yet."""

    def __init__(self, start: int, stop: int) -> None:
        super().__init__(start, stop)
        self.start, self.stop = start, stop


class SparseFile(io.RawIOBase):
    """A seekable in-memory view of a remote file, holding only the spans fetched so far."""

    def __init__(self, size: int) -> None:
        self.size, self.pos = size, 0
        self.spans: list[tuple[int, bytes]] = []

    def add(self, start: int, data: bytes) -> None:
        merged: list[tuple[int, bytes]] = []
        for s, d in sorted([*self.spans, (start, data)]):
            if merged and s <= merged[-1][0] + len(merged[-1][1]):
                m, md = merged[-1]
                merged[-1] = (m, md + d[m + len(md) - s :])
            else:
                merged.append((s, d))
        self.spans = merged

    def gap(self, start: int, stop: int) -> tuple[int, int]:
        """The first span of [start, stop) not held yet."""
        for s, d in self.spans:
            if s <= start < s + len(d):
                start = s + len(d)
            elif start < s < stop:
                return start, s
        return start, stop

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: self.size}[whence]
        self.pos = base + offset
        return self.pos

    def readinto(self, buffer: Any) -> int:
        stop = min(self.pos + len(buffer), self.size)
        if stop <= self.pos:
            return 0
        for s, d in self.spans:
            if s <= self.pos and stop <= s + len(d):
                chunk = d[self.pos - s : stop - s]
                buffer[: len(chunk)] = chunk
                self.pos = stop
                return len(chunk)
        raise Missing(*self.gap(self.pos, stop))


class Fetcher:
    """Range GETs over one client: a concurrency cap, and retries with backoff and jitter."""

    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        concurrency: int,
        policy: RetryPolicy = RetryPolicy(),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.client, self.policy, self.sleep = client, policy, sleep
        self.limit = asyncio.Semaphore(concurrency)
        self.rng = rng or random.Random(0)

    async def get(self, url: str, label: str, span: str | None = None) -> httpx2.Response:
        """One GET, retried on connection errors, timeouts, 429 and 5xx; other errors fail fast."""
        headers = {"Range": span} if span else {}
        cause: Exception | None = None
        for attempt in range(1, self.policy.max_attempts + 1):
            wait = None
            try:
                async with self.limit, self.client.stream("GET", url, headers=headers) as r:
                    if r.is_success:
                        if span and r.status_code != 206:
                            raise FetchError(f"{label}: {url} ignored the range ({r.status_code})")
                        await r.aread()
                        return r
                    if r.status_code != 429 and r.status_code < 500:
                        raise FetchError(f"{label}: HTTP {r.status_code} for {url}")
                    cause = FetchError(f"{label}: HTTP {r.status_code} for {url}")
                    wait = retry_after(r.headers.get("Retry-After"))
            except RETRY_ERRORS as error:
                cause = error
            if attempt == self.policy.max_attempts:
                break
            delay = self.policy.backoff(attempt, self.rng) if wait is None else wait
            await self.sleep(min(delay, self.policy.max_delay))
        raise FetchError(
            f"{label}: {url} failed after {self.policy.max_attempts} attempts: {cause!r}"
        ) from cause

    async def range(self, url: str, label: str, span: str) -> tuple[int, int, bytes]:
        """A ranged body: (start, total size, bytes), checked against `Content-Range`."""
        r = await self.get(url, label, f"bytes={span}")
        found = CONTENT_RANGE.fullmatch(r.headers.get("Content-Range", ""))
        if not found:
            raise FetchError(f"{label}: {url} sent no usable Content-Range")
        start, last, total = map(int, found.groups())
        if len(r.content) != last - start + 1:
            raise FetchError(f"{label}: {url} sent {len(r.content)} bytes for {span}")
        return start, total, r.content


class RemoteLog:
    """One `.eval` log: its tail, central directory and needed members, held in memory."""

    def __init__(self, fetcher: Fetcher, url: str, run_id: str) -> None:
        self.fetcher, self.url, self.run_id = fetcher, url, run_id
        self.fetched = 0
        self.file = SparseFile(0)

    async def _load(self, start: int, stop: int) -> None:
        got, _, data = await self.fetcher.range(self.url, self.run_id, f"{start}-{stop - 1}")
        if got != start:
            raise FetchError(f"{self.run_id}: {self.url} answered {start} from {got}")
        self.file.add(start, data)
        self.fetched += len(data)

    async def open(self) -> zipfile.ZipFile:
        """Fetch the tail, then whatever `zipfile` asks for to read the central directory."""
        start, total, data = await self.fetcher.range(self.url, self.run_id, f"-{TAIL_BYTES}")
        self.file = SparseFile(total)
        self.file.add(start, data)
        self.fetched += len(data)
        for _ in range(4):
            try:
                log = zipfile.ZipFile(self.file)
            except Missing as gap:
                await self._load(gap.start, gap.stop)
            else:
                async with asyncio.TaskGroup() as group:
                    for name in MEMBERS:
                        group.create_task(self._member(log.getinfo(name)))
                return log
        raise FetchError(f"{self.run_id}: {self.url} central directory not found")

    async def _member(self, info: zipfile.ZipInfo) -> None:
        """The member's local header, then its name, extra field and compressed data."""
        head = info.header_offset
        await self._load(head, head + LOCAL_HEADER)
        self.file.seek(head + 26)
        name_len, extra_len = struct.unpack("<HH", self.file.read(4))
        body = head + LOCAL_HEADER
        await self._load(body, body + name_len + extra_len + info.compress_size)


async def _inventory(fetcher: Fetcher) -> tuple[str, dict[str, str]]:
    """The run inventory CSV's sha256 and its `id` → `Logs` column."""
    archive = (await fetcher.get(CSV_URL, "inventory")).content
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        raw = z.read(CSV_MEMBER)
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8")))
    return hashlib.sha256(raw).hexdigest(), {row["id"]: row["Logs"] for row in rows}


async def _fetch_run(
    fetcher: Fetcher, run_id: str
) -> tuple[tuple[list[dict[str, Any]], str], dict[str, Any]]:
    remote = RemoteLog(fetcher, LOG_URL.format(run_id), run_id)
    with await remote.open() as log:
        methods = sorted({log.getinfo(name).compress_type for name in MEMBERS})
        run = extract_run(log, run_id)
    source = {"log_bytes": remote.file.size, "fetched_bytes": remote.fetched}
    return run, source | {"zip_methods": methods}


async def fetch_all(
    run_ids: Iterable[str] = RUN_IDS,
    *,
    concurrency: int = DEFAULT_CONCURRENCY,
    transport: httpx2.AsyncBaseTransport | None = None,
    policy: RetryPolicy = RetryPolicy(),
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> tuple[str, list[tuple[list[dict[str, Any]], str]], dict[str, dict[str, Any]]]:
    """The inventory hash, each run's rows in `run_ids` order, and each run's source record."""
    limits = httpx2.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx2.AsyncClient(timeout=TIMEOUT, limits=limits, transport=transport) as client:
        fetcher = Fetcher(client, concurrency=concurrency, policy=policy, sleep=sleep)
        csv_sha256, logs = await _inventory(fetcher)
        run_ids = list(run_ids)
        for run_id in run_ids:
            if run_id not in logs:
                raise FetchError(f"{run_id} is not in Epoch's {CSV_MEMBER}")
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(_fetch_run(fetcher, run_id)) for run_id in run_ids]
    runs, sources = [], {}
    for run_id, task in zip(run_ids, tasks, strict=True):
        run, source = task.result()
        runs.append(run)
        sources[run_id] = {"csv_logs_url": logs[run_id], **source}
    return csv_sha256, runs, sources


app = typer.Typer(help=__doc__.splitlines()[0], add_completion=False)


@app.command()
def fetch(
    out: Annotated[Path, typer.Option(help="Output directory.")] = Path("data/epoch"),
    concurrency: Annotated[
        int, typer.Option(min=1, help="Concurrent range requests.")
    ] = DEFAULT_CONCURRENCY,
) -> None:
    """Rebuild the Epoch fixture and its source record from Epoch's logs."""
    csv_sha256, runs, sources = asyncio.run(fetch_all(concurrency=concurrency))
    for run_id, source in sources.items():
        typer.echo(f"{run_id} {source}", err=True)

    out.mkdir(parents=True, exist_ok=True)
    (out / f"{SCENARIO}.jsonl").write_text(to_jsonl(keep_newest(runs)), encoding="utf-8")
    source = {
        "fetched_on": datetime.date.today().isoformat(),
        "inventory": {"url": CSV_URL, "member": CSV_MEMBER, "sha256": csv_sha256},
        "log_url": LOG_URL,
        "runs": sources,
    }
    (out / "source.json").write_text(json.dumps(source, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    app()
