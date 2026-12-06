"""Build the committed Epoch fixture from Epoch's Inspect logs. Network; maintainers only.

Each `.eval` log is a zip. Only `header.json` and `summaries.json` are read, through HTTP
range requests, so a multi-gigabyte log costs about a megabyte. Members are zstd (method 93)
or deflate (method 8) depending on the Inspect version; the stdlib reads both.

Licensing boundary (docs/PRD.md §3): the fixture is built from an allowlist. Prompts,
transcripts, patches, test output, score explanations and metadata never leave this module.

    uv run python -m cost_pipeline.ingest.fetch [--out data/epoch]
"""

import argparse
import csv
import datetime
import hashlib
import io
import json
import urllib.request
import zipfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from cost_pipeline.ingest.epoch import SCENARIO, USAGE_FIELDS, EpochRow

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
    """A log that does not have the shape the fixture relies on."""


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


class RangeFile(io.RawIOBase):
    """A read-only, seekable view of a remote file, served by HTTP range requests."""

    def __init__(self, url: str) -> None:
        self.url, self.pos, self.fetched = url, 0, 0
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30) as r:
            self.size = int(r.headers["Content-Length"])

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
        wanted = min(len(buffer), self.size - self.pos)
        if wanted <= 0:
            return 0
        span = f"bytes={self.pos}-{self.pos + wanted - 1}"
        request = urllib.request.Request(self.url, headers={"Range": span})
        with urllib.request.urlopen(request, timeout=120) as r:
            data = r.read()
        buffer[: len(data)] = data
        self.pos += len(data)
        self.fetched += len(data)
        return len(data)


def _inventory() -> tuple[str, dict[str, str]]:
    """The run inventory CSV's sha256 and its `id` → `Logs` column."""
    with urllib.request.urlopen(CSV_URL, timeout=60) as r:
        archive = r.read()
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        raw = z.read(CSV_MEMBER)
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8")))
    return hashlib.sha256(raw).hexdigest(), {row["id"]: row["Logs"] for row in rows}


def _fetch_run(run_id: str) -> tuple[tuple[list[dict[str, Any]], str], dict[str, Any]]:
    remote = RangeFile(LOG_URL.format(run_id))
    with zipfile.ZipFile(io.BufferedReader(remote, buffer_size=1 << 20)) as log:
        methods = sorted(
            {log.getinfo(name).compress_type for name in ("header.json", "summaries.json")}
        )
        run = extract_run(log, run_id)
    return run, {"log_bytes": remote.size, "fetched_bytes": remote.fetched, "zip_methods": methods}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path("data/epoch"))
    args = parser.parse_args(argv)

    csv_sha256, logs = _inventory()
    runs, sources = [], {}
    for run_id in RUN_IDS:
        if run_id not in logs:
            raise FetchError(f"{run_id} is not in Epoch's {CSV_MEMBER}")
        run, source = _fetch_run(run_id)
        runs.append(run)
        sources[run_id] = {"csv_logs_url": logs[run_id], **source}
        print(run_id, source)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{SCENARIO}.jsonl").write_text(to_jsonl(keep_newest(runs)), encoding="utf-8")
    source = {
        "fetched_on": datetime.date.today().isoformat(),
        "inventory": {"url": CSV_URL, "member": CSV_MEMBER, "sha256": csv_sha256},
        "log_url": LOG_URL,
        "runs": sources,
    }
    (args.out / "source.json").write_text(json.dumps(source, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
