"""Filesystem paths for the v2026 pipeline (isolated from the 2024 POC)."""

from __future__ import annotations

from pathlib import Path

from src.db import DATA_PROCESSED, DATA_RAW, PROJECT_ROOT

RAW_ZIPS = DATA_RAW / "zips"
RAW_2024_BASELINE = DATA_RAW / "2024"  # POC monthly CSVs — leave untouched
RAW_2024_FULL = DATA_RAW / "2024_full"  # official full-year ZIP extract
RAW_2025 = DATA_RAW / "2025"
RAW_2026 = DATA_RAW / "2026"

V2026_PROCESSED = DATA_PROCESSED / "v2026"
V2026_STAGED = V2026_PROCESSED / "staged_parquet"
V2026_DB_PATH = V2026_PROCESSED / "bikeshare_v2026.duckdb"

REPORTS_INGESTION = PROJECT_ROOT / "reports" / "v2026" / "ingestion"

# Declared modeling span (inclusive calendar bounds).
SPAN_START = "2024-01-01"
SPAN_END = "2026-09-30"

# Adjacent split (approved).
TRAIN_END = "2026-05-31"
VAL_START = "2026-06-01"
VAL_END = "2026-07-31"
TEST_START = "2026-08-01"
TEST_END = "2026-09-30"
