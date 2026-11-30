"""One-off schema probe for Phase A — prints headers/samples from raw CSVs."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = [
    ROOT / "data/raw/2024/Bike share ridership 2024-01.csv",
    ROOT / "data/raw/2024_full/bikeshare-ridership-2024.csv",
    ROOT / "data/raw/2025/bikeshare_2025_01.csv",
    ROOT / "data/raw/2025/bikeshare_2025_06.csv",
    ROOT / "data/raw/2026/bikeshare-ridership-2026.csv",
]


def read_head(path: Path, n: int = 5) -> tuple[pd.DataFrame, str]:
    last: Exception | None = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return pd.read_csv(path, encoding=enc, nrows=n, low_memory=False), enc
        except UnicodeDecodeError as exc:
            last = exc
    raise RuntimeError(f"Could not decode {path}") from last


def main() -> None:
    for path in SAMPLES:
        print("=" * 80)
        print(path.relative_to(ROOT))
        df, enc = read_head(path, 3)
        print("encoding:", enc)
        print("columns:", list(df.columns))
        print("dtypes:")
        print(df.dtypes.to_string())
        print("sample:")
        print(df.head(3).to_string())


if __name__ == "__main__":
    main()
