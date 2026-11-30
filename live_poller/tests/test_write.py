"""Unit tests for status flattening (no network)."""

from __future__ import annotations

from datetime import datetime, timezone

from gbfs_poller.write import status_rows


def test_status_rows_pivot_vehicle_types():
    payload = {
        "last_updated": "2026-11-22T17:00:00Z",
        "ttl": 10,
        "data": {
            "stations": [
                {
                    "station_id": "7000",
                    "num_vehicles_available": 2,
                    "num_docks_available": 10,
                    "is_installed": True,
                    "is_renting": True,
                    "is_returning": False,
                    "vehicle_types_available": [
                        {"vehicle_type_id": "ICONIC", "count": 1},
                        {"vehicle_type_id": "BOOST", "count": 1},
                    ],
                }
            ]
        },
    }
    rows = status_rows(payload, poll_ts_utc=datetime(2026, 11, 22, 17, 0, tzinfo=timezone.utc))
    assert len(rows) == 1
    row = rows[0]
    assert row["station_id"] == "7000"
    assert row["num_vehicles_available"] == 2
    assert row["vehicle_ICONIC"] == 1
    assert row["vehicle_BOOST"] == 1
    assert row["vehicle_EFIT"] == 0
    assert row["status"] is None  # v3 Toronto feed omits status
