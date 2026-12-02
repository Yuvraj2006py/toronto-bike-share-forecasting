export interface HourContext {
  hour_ts: string
  weekday: string
  hour_of_day: number
  is_weekend: boolean
  is_holiday: boolean
  temp_c: number | null
  precip_mm: number | null
  wind_speed_kmh: number | null
  horizon: string
}

export interface Demo {
  from_clock: boolean
  clock_local: string | null
  note: string
}

export interface StationProps {
  station_id: number
  name: string
  gbm_pred: number | null
  gbm_median?: number | null
  actual: number | null
  /** Live only: what the station holds right now. */
  bikes?: number | null
  docks?: number | null
  capacity?: number | null
  renting?: boolean
}

export interface StationFeature {
  type: 'Feature'
  geometry: { type: 'Point'; coordinates: [number, number] }
  properties: StationProps
}

export interface StationCollection {
  type: 'FeatureCollection'
  features: StationFeature[]
}

export interface MapStats {
  stations_on_map: number
  stations_missing_geo: number
  predicted_total: number | null
  actual_total: number | null
  /** Live only: stations renting with no bikes, or with no free docks. */
  empty?: number
  full?: number
}

export interface LiveScore {
  hours: number
  rows?: number
  gbm_mae?: number
  mean_departures?: number
  predicted_total?: number
  estimated_total?: number
  baseline_mae?: number
  gbm_mae_on_baseline_rows?: number
}

/** Freshness and quality of the live feed and forecast. */
export interface LiveInfo {
  polled_at_utc: string
  age_sec: number
  stale: boolean
  forecast_hour: string | null
  forecast_generated_at_utc: string | null
  forecast_is_current: boolean
  history: { hours_with_estimates: number; first_hour: string | null; lag_168h_share: number; full: boolean } | null
  recent_score: LiveScore | null
  source: string
}

export interface MapResponse {
  context: HourContext
  demo: Demo
  stats: MapStats
  features: StationCollection
  live?: LiveInfo
}

export interface SeriesPoint {
  hour_ts: string
  actual: number | null
  gbm_pred: number | null
  weekly_naive: number | null
  baseline?: number | null
}

export interface StationAccuracy {
  hours: number
  gbm_mae: number | null
  baseline_mae: number | null
  baseline: string
  actual_total: number | null
  predicted_total: number | null
}

export interface StationResponse {
  station: {
    station_id: number
    name: string
    lat: number
    lon: number
    capacity: number | null
  }
  context: HourContext
  predictions: {
    actual: number | null
    weekly_naive: number | null
    gbm_pred: number | null
    gbm_median?: number | null
    station_how_4w?: number | null
    poisson_pred?: number | null
  }
  accuracy?: StationAccuracy | null
  lags: {
    lag_1h: number | null
    lag_24h: number | null
    lag_168h: number | null
    roll_mean_24h: number | null
  }
  series: SeriesPoint[]
  now?: { bikes: number; docks: number; renting: boolean; polled_at_utc: string } | null
  live?: LiveInfo
}

export interface DayHour {
  hour_ts: string
  predicted_total: number | null
  actual_total: number | null
}

export interface DayResponse {
  day: string
  hours: DayHour[]
}

export interface Attribution {
  label: string
  url: string
}

export interface MetaResponse {
  hour_min: string
  hour_max: string
  hours: number
  stations_on_map: number
  stations_missing_geo: number
  pred_scale_max: number
  mae_check: Record<string, unknown>
  model_version?: string
  window_label?: string
  weather_note?: string
  baseline?: string
  attribution: Attribution[]
}

/** Every station's stock now and its chance of a bike / a free dock on a 5-minute grid. */
export interface OutlookResponse {
  step_min: number
  steps: number
  forecast_hour: string | null
  stations: import('../lib/rider').OutlookStation[]
  live: LiveInfo
}

/** /api/live/ops: what the people moving bikes need in the next hour (terms in GLOSSARY.md). */
export interface OpsStation {
  id: number
  name: string
  lat: number
  lon: number
  bikes: number
  docks: number
  capacity: number | null
  dep_rate: number | null
  arr_rate: number | null
  turned_away_pickup: number
  turned_away_dropoff: number
  /** Minutes until it is more likely empty (needs bikes) or full (needs space) than not. */
  by_min: number | null
  /** Bikes to bring (needs bikes) or to clear (needs space). */
  move: number
  /** Even filling (or emptying) it would not hold the hour at 90%. */
  all_of_it: boolean
}

export interface OpsList {
  count: number
  turned_away: number
  move: number
  stations: OpsStation[]
}

export interface OpsPoint {
  id: number
  name: string
  lat: number
  lon: number
  bikes: number
  docks: number
  turned_away_pickup: number
  turned_away_dropoff: number
}

export interface RecordDay {
  day: string
  hours: number
  predicted: number
  estimated: number
  bias_pct: number | null
  mae: number | null
  baseline_rows: number
  baseline_mae: number | null
  mae_on_baseline_rows: number | null
}

export type CheckStatus = 'pass' | 'fail' | 'waiting'

export type RecordCheck =
  | { id: 'beats_last_week'; status: CheckStatus; model_mae: number | null; baseline_mae: number | null; rows: number }
  | { id: 'totals_within_10'; status: CheckStatus; worst_day: string | null; worst_bias_pct: number | null }
  | {
      id: 'odds_come_true'
      status: CheckStatus
      worst_gap_pts: number | null
      hours: number | null
      horizon_min: number
      bins?: { stated: number; happened: number; n: number }[]
    }

export interface TrackRecord {
  days: RecordDay[]
  full_days: number
  checks: RecordCheck[]
  record_days: number
  odds_span: [string, string] | null
}

export interface OpsResponse {
  forecast_hour: string | null
  /** False when no station had forecast rates: the lists are empty for want of a forecast. */
  have_forecast: boolean
  as_of_utc: string
  map: OpsPoint[]
  needs_bikes: OpsList
  needs_space: OpsList
  record: TrackRecord
  live: LiveInfo
}
