"""Compact one COMPLETED day of station_status poll files into one Parquet file.

Safety rules:
  * Never touches today's (UTC) partition or a partition still receiving files.
  * Sources are only read; they are deleted only with --delete-sources, and only
    after verification of the final compacted file passes.
  * Output is written to a temp name, verified, then atomically renamed.
  * --dry-run writes nothing into the data dir (verification output goes to the
    OS temp dir and is removed).

Usage (from live_poller/):
    python -m gbfs_poller.compact --data-dir ../data/live --date 2026-11-22 --dry-run
    python -m gbfs_poller.compact --data-dir ../data/live --date 2026-11-22
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

SOURCE_GLOB = "poll_*.parquet"
FINAL_NAME = "compacted.parquet"
TMP_NAME = ".compacted.parquet.tmp"
KEY_COLS = ("station_id", "poll_ts_utc")
# A partition whose newest file was modified more recently than this is "in progress".
QUIET_SECONDS = 300


class CompactionError(RuntimeError):
    pass


@dataclass(frozen=True)
class Counts:
    rows: int
    distinct_keys: int


def day_dir(data_dir: Path, day: str) -> Path:
    return data_dir / "station_status" / f"date={day}"


def list_sources(directory: Path) -> list[Path]:
    return sorted(directory.glob(SOURCE_GLOB))


def check_day_completed(day: str, sources: list[Path], now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    d = date.fromisoformat(day)
    if d >= now.date():
        raise CompactionError(f"refusing: {day} is today or in the future (UTC)")
    # Poller partitions by UTC day, so only the day right before "today" could
    # still be receiving late files; guard with a file-age check.
    if sources and d >= now.date() - timedelta(days=1):
        newest = max(p.stat().st_mtime for p in sources)
        if now.timestamp() - newest < QUIET_SECONDS:
            raise CompactionError(
                f"refusing: newest source file for {day} was written <{QUIET_SECONDS}s ago"
            )


def _distinct_keys(key_tables: list[pa.Table]) -> int:
    """Distinct (station_id, poll_ts_utc) count, computed in Arrow (memory-light on small VMs)."""
    if not key_tables:
        return 0
    return pa.concat_tables(key_tables).group_by(list(KEY_COLS)).aggregate([]).num_rows


def count_sources(sources: list[Path]) -> tuple[Counts, pa.Schema]:
    """Row count and distinct key count across all source files (read-only)."""
    rows = 0
    keys: list[pa.Table] = []
    schema: pa.Schema | None = None
    for p in sources:
        f = pq.ParquetFile(p)
        s = f.schema_arrow
        if schema is None:
            schema = s
        elif not s.equals(schema, check_metadata=False):
            raise CompactionError(f"schema mismatch in {p.name}; refusing to compact")
        rows += f.metadata.num_rows
        keys.append(f.read(columns=list(KEY_COLS)))
    if schema is None:
        raise CompactionError("no source files found")
    return Counts(rows, _distinct_keys(keys)), schema


def count_output(path: Path) -> Counts:
    f = pq.ParquetFile(path)
    return Counts(f.metadata.num_rows, _distinct_keys([f.read(columns=list(KEY_COLS))]))


def write_merged(sources: list[Path], schema: pa.Schema, out_path: Path) -> None:
    with pq.ParquetWriter(out_path, schema) as writer:
        for p in sources:
            writer.write_table(pq.ParquetFile(p).read())


def verify(source: Counts, output: Counts) -> None:
    if output.rows != source.rows:
        raise CompactionError(f"row count mismatch: sources={source.rows} output={output.rows}")
    if output.distinct_keys != source.distinct_keys:
        raise CompactionError(
            f"distinct (station_id, poll_ts_utc) mismatch: "
            f"sources={source.distinct_keys} output={output.distinct_keys}"
        )


def compact_day(
    data_dir: Path,
    day: str,
    *,
    dry_run: bool = False,
    delete_sources: bool = False,
    now: datetime | None = None,
) -> dict:
    directory = day_dir(data_dir, day)
    if not directory.is_dir():
        raise CompactionError(f"no partition at {directory}")
    sources = list_sources(directory)
    check_day_completed(day, sources, now)
    final = directory / FINAL_NAME
    if final.exists():
        raise CompactionError(f"refusing: {final} already exists")
    if delete_sources and dry_run:
        raise CompactionError("--delete-sources cannot be combined with --dry-run")

    src_counts, schema = count_sources(sources)

    if dry_run:
        tmp_dir = tempfile.mkdtemp(prefix="compact_dryrun_")
        tmp = Path(tmp_dir) / TMP_NAME
    else:
        tmp = directory / TMP_NAME
    try:
        write_merged(sources, schema, tmp)
        out_counts = count_output(tmp)
        verify(src_counts, out_counts)  # raises on mismatch
        if dry_run:
            size = tmp.stat().st_size
            return _report(day, sources, src_counts, out_counts, size, final, "dry-run", False)
        os.replace(tmp, final)  # atomic within the same directory
    finally:
        if tmp.exists():
            tmp.unlink()
        if dry_run:
            try:
                tmp.parent.rmdir()
            except OSError:
                pass

    deleted = False
    if delete_sources:
        # Re-verify the *final* file before removing anything.
        verify(src_counts, count_output(final))
        for p in sources:
            p.unlink()
        deleted = True
    return _report(day, sources, src_counts, out_counts, final.stat().st_size, final, "written", deleted)


def _report(day, sources, src, out, size, final, mode, deleted) -> dict:
    return {
        "day": day,
        "mode": mode,
        "source_files": len(sources),
        "source_rows": src.rows,
        "source_distinct_keys": src.distinct_keys,
        "output_rows": out.rows,
        "output_distinct_keys": out.distinct_keys,
        "output_bytes": size,
        "output_path": str(final),
        "verified": True,
        "sources_deleted": deleted,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--date", help="UTC day YYYY-MM-DD (default: yesterday UTC)")
    ap.add_argument("--dry-run", action="store_true", help="verify only; write nothing to data dir")
    ap.add_argument(
        "--delete-sources",
        action="store_true",
        help="delete source poll files after the compacted file is verified (default: off)",
    )
    args = ap.parse_args(argv)
    day = args.date or (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    try:
        report = compact_day(
            args.data_dir, day, dry_run=args.dry_run, delete_sources=args.delete_sources
        )
    except CompactionError as e:
        print(f"RED: {e}", file=sys.stderr)
        return 1
    for k, v in report.items():
        print(f"{k}: {v}")
    print("GREEN: verification passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
