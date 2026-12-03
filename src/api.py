"""Phase 6 prediction API for the Toronto map app.

Run from project root (after `python -m src.v2026.app_prep`):
    uvicorn src.api:app --reload --port 8000
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, ConfigDict

from src.app_data import TORONTO, resolve_demo_hour, to_toronto_local
from src.app_store import AppStore, DataUnavailable, HourNotFound, StationNotFound
from src.db import DATA_PROCESSED, PROJECT_ROOT
from src.live.store import LiveStationNotFound, LiveStore, LiveUnavailable

Clock = Callable[[], datetime]

# v2026 app data (python -m src.v2026.app_prep); APP_DATA_DIR overrides the folder.
DEFAULT_DATA_DIR = DATA_PROCESSED / "v2026" / "app"
# Live poller folder (station_status, station_information, derived/, forecast/); LIVE_DATA_DIR overrides.
DEFAULT_LIVE_DIR = PROJECT_ROOT / "data" / "live"


class Health(BaseModel):
    status: str
    data_loaded: bool
    detail: str | None = None


class Demo(BaseModel):
    from_clock: bool
    clock_local: str | None = None
    note: str


class MapResponse(BaseModel):
    context: dict[str, Any]
    demo: Demo
    stats: dict[str, Any]
    features: dict[str, Any]


class StationResponse(BaseModel):
    station: dict[str, Any]
    context: dict[str, Any]
    predictions: dict[str, float | None]
    accuracy: dict[str, Any] | None = None
    lags: dict[str, float | None]
    series: list[dict[str, Any]]


class MetaResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    hour_min: str
    hour_max: str
    hours: int
    stations_on_map: int
    stations_missing_geo: int
    pred_scale_max: float
    mae_check: dict[str, Any]
    model_version: str
    window_label: str
    weather_note: str
    baseline: str
    attribution: list[dict[str, str]]


def _store(request: Request) -> AppStore:
    store: AppStore | None = request.app.state.store
    if store is None:
        raise HTTPException(status_code=503, detail=request.app.state.load_error)
    return store


def _resolve_hour(request: Request, store: AppStore, hour: datetime | None) -> tuple[pd.Timestamp, Demo]:
    if hour is not None:
        ts = pd.Timestamp(to_toronto_local(hour)).floor("h")
        return ts, Demo(from_clock=False, note=f"Hour chosen by you, {store.window_label} test window")
    now = request.app.state.clock()
    ts = resolve_demo_hour(now, store.hours)
    return ts, Demo(
        from_clock=True,
        clock_local=to_toronto_local(now).isoformat(timespec="minutes"),
        note=f"Mapped from your Toronto clock to the same weekday and hour in {store.window_label}",
    )


router = APIRouter(prefix="/api", tags=["map"])


@router.get("/health")
def health(request: Request) -> Health:
    loaded = request.app.state.store is not None
    return Health(status="ok", data_loaded=loaded,
                  detail=None if loaded else request.app.state.load_error)


@router.get("/meta")
def meta(request: Request) -> MetaResponse:
    return MetaResponse(**_store(request).meta_payload())


@router.get("/map")
def city_map(
    request: Request,
    hour: Annotated[datetime | None, Query(description="Demo hour (Toronto local, ISO 8601)")] = None,
) -> MapResponse:
    store = _store(request)
    ts, demo = _resolve_hour(request, store, hour)
    try:
        payload = store.map_payload(ts)
    except HourNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return MapResponse(demo=demo, **payload)


class DayResponse(BaseModel):
    day: str
    hours: list[dict[str, Any]]


@router.get("/day")
def day_curve(
    request: Request,
    hour: Annotated[datetime | None, Query(description="Any hour of the day (Toronto local, ISO 8601)")] = None,
) -> DayResponse:
    """Citywide expected and actual rides for every hour of one day (the time strip's curve)."""
    store = _store(request)
    ts, _ = _resolve_hour(request, store, hour)
    try:
        payload = store.day_payload(ts)
    except HourNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return DayResponse(**payload)


class FlowsResponse(BaseModel):
    hour_ts: str
    flows: list[dict[str, Any]]
    shown_trips: int
    hour_trips: int


@router.get("/flows")
def ride_flows(
    request: Request,
    hour: Annotated[datetime | None, Query(description="Demo hour (Toronto local, ISO 8601)")] = None,
) -> FlowsResponse:
    """Where that replay hour's rides went: the busiest area-to-area connections (about 1.2 km areas),
    with the share of the hour's rides they carry. Empty for an hour with none worth drawing."""
    store = _store(request)
    ts, _ = _resolve_hour(request, store, hour)
    return FlowsResponse(**store.flows_payload(ts))


@router.get("/station/{station_id}")
def station_detail(
    request: Request,
    station_id: Annotated[int, PathParam(ge=1)],
    hour: Annotated[datetime | None, Query(description="Demo hour (Toronto local, ISO 8601)")] = None,
) -> StationResponse:
    store = _store(request)
    ts, _ = _resolve_hour(request, store, hour)
    try:
        payload = store.station_payload(station_id, ts)
    except (HourNotFound, StationNotFound) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return StationResponse(**payload)


live_router = APIRouter(prefix="/api/live", tags=["live"])


def _live(request: Request) -> LiveStore:
    return request.app.state.live


def _live_call(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return fn()
    except LiveUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LiveStationNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class LiveMapResponse(MapResponse):
    live: dict[str, Any]


class LiveStationResponse(StationResponse):
    now: dict[str, Any] | None = None
    # chance of a bike / a free dock when the forecast hour ends (the same chain as /ops)
    outlook: dict[str, float | int] | None = None
    live: dict[str, Any]


@live_router.get("")
def live_map(request: Request) -> LiveMapResponse:
    """Every station now: bikes and docks from the newest poll, and the forecast for this hour."""
    return LiveMapResponse(**_live_call(_live(request).map_payload))


class OutlookResponse(BaseModel):
    step_min: int
    steps: int
    forecast_hour: str | None
    as_of_utc: str | None = None
    stations: list[dict[str, Any]]
    live: dict[str, Any]


@live_router.get("/outlook")
def live_outlook(request: Request) -> OutlookResponse:
    """Every station's stock now and its chance of a bike / a free dock at 5, 10, ... 60 minutes.
    The rider app combines these with the person's walking time on the device."""
    return OutlookResponse(**_live_call(_live(request).outlook_payload))


@live_router.get("/ops")
def live_ops(request: Request) -> dict[str, Any]:
    """For the people moving bikes: stations that need bikes or space in the next hour, ranked by
    riders turned away, every station's pressure for the map, and the track record."""
    return _live_call(_live(request).ops_payload)


@live_router.get("/day")
def live_day(request: Request) -> DayResponse:
    """Today so far: departures estimated from the poller and what the model expected, per hour."""
    return DayResponse(**_live_call(_live(request).day_payload))


@live_router.get("/station/{station_id}")
def live_station(request: Request, station_id: Annotated[int, PathParam(ge=1)]) -> LiveStationResponse:
    store = _live(request)
    return LiveStationResponse(**_live_call(lambda: store.station_payload(station_id)))


def _default_clock() -> datetime:
    return datetime.now(TORONTO)


def create_app(data_dir: Path | None = None, clock: Clock = _default_clock,
               live_dir: Path | None = None) -> FastAPI:
    directory = Path(data_dir or os.environ.get("APP_DATA_DIR", DEFAULT_DATA_DIR))
    live_directory = Path(live_dir or os.environ.get("LIVE_DATA_DIR", DEFAULT_LIVE_DIR))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            app.state.store = AppStore.load(directory)
            app.state.load_error = None
        except DataUnavailable as exc:
            app.state.store = None
            app.state.load_error = str(exc)
            print(f"[api] data unavailable: {exc}")
        # the rider outlook takes ~2 s to build: do the first one before anyone asks
        threading.Thread(target=app.state.live.warm, name="outlook-warm", daemon=True).start()
        yield

    app = FastAPI(title="Toronto Bike Share demand map", version="1.0.0", lifespan=lifespan)
    app.state.clock = clock
    app.state.store = None
    app.state.load_error = "data not loaded yet"
    app.state.live = LiveStore(live_directory, now=lambda: clock().astimezone())
    origins = os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://localhost:8080")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in origins.split(",") if o.strip()],
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    # the station outlook is ~290 KB of JSON; compressed it is a fraction of that on a phone
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.include_router(router)
    app.include_router(live_router)
    return app


app = create_app()
