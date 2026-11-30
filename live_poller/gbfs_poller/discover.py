"""Discover GBFS feed URLs from auto-discovery JSON (do not hardcode endpoints)."""

from __future__ import annotations

from typing import Any

import requests

DEFAULT_GBFS_URL = "https://toronto.publicbikesystem.net/customer/gbfs/v3.0/gbfs.json"


class DiscoveryError(RuntimeError):
    pass


def discover_feeds(
    gbfs_url: str = DEFAULT_GBFS_URL,
    *,
    timeout: float = 30.0,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Return {feed_name: url, ...} plus discovery metadata."""
    http = session or requests.Session()
    resp = http.get(gbfs_url, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    feeds = payload.get("data", {}).get("feeds")
    if not isinstance(feeds, list) or not feeds:
        raise DiscoveryError(f"No feeds list in discovery response from {gbfs_url}")
    by_name: dict[str, str] = {}
    for item in feeds:
        name = item.get("name")
        url = item.get("url")
        if isinstance(name, str) and isinstance(url, str) and name and url:
            by_name[name] = url
    if "station_status" not in by_name:
        raise DiscoveryError("station_status missing from GBFS discovery feeds")
    if "station_information" not in by_name:
        raise DiscoveryError("station_information missing from GBFS discovery feeds")
    return {
        "feeds": by_name,
        "discovery_last_updated": payload.get("last_updated"),
        "discovery_ttl": payload.get("ttl"),
        "discovery_version": payload.get("version"),
        "cache_control": resp.headers.get("Cache-Control"),
    }


def parse_max_age(cache_control: str | None) -> int | None:
    """Extract max-age seconds from a Cache-Control header, if present."""
    if not cache_control:
        return None
    for part in cache_control.split(","):
        part = part.strip().lower()
        if part.startswith("max-age="):
            try:
                return int(part.split("=", 1)[1].strip())
            except ValueError:
                return None
        if part.startswith("s-maxage="):
            try:
                return int(part.split("=", 1)[1].strip())
            except ValueError:
                return None
    return None
