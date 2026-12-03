import type { SeriesPoint } from '../api/types'
import { formatHourShort } from '../lib/hour'

const W = 300
const H = 96
const PAD = { top: 8, right: 8, bottom: 18, left: 8 }

type SeriesKey = 'actual' | 'gbm_pred' | 'weekly_naive' | 'baseline'

function pathFor(points: SeriesPoint[], key: SeriesKey, yMax: number): string {
  const innerW = W - PAD.left - PAD.right
  const innerH = H - PAD.top - PAD.bottom
  const step = points.length > 1 ? innerW / (points.length - 1) : 0
  let d = ''
  let pen = false
  points.forEach((p, i) => {
    const v = p[key] ?? null
    if (v === null) {
      pen = false
      return
    }
    const x = PAD.left + i * step
    const y = PAD.top + innerH - (v / yMax) * innerH
    d += `${pen ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`
    pen = true
  })
  return d
}

export function Sparkline({ series, actualLabel = 'Actual' }: { series: SeriesPoint[]; actualLabel?: string }) {
  if (series.length < 2) return <p className="muted">Not enough history for a trend.</p>
  const hasBaseline = series.some((p) => p.baseline !== undefined && p.baseline !== null)
  const refKey: SeriesKey = hasBaseline ? 'baseline' : 'weekly_naive'
  const hasRef = series.some((p) => (p[hasBaseline ? 'baseline' : 'weekly_naive'] ?? null) !== null)
  const refLabel = hasBaseline ? '4-week avg' : 'Last week'
  const values = series
    .flatMap((p) => [p.actual, p.gbm_pred, p[refKey] ?? null])
    .filter((v): v is number => v !== null)
  const yMax = Math.max(1, ...values)
  const first = series[0] as SeriesPoint
  const last = series[series.length - 1] as SeriesPoint
  const lastX = W - PAD.right
  const innerH = H - PAD.top - PAD.bottom
  const lastY = last.gbm_pred === null ? null : PAD.top + innerH - (last.gbm_pred / yMax) * innerH

  return (
    <figure className="spark">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Bikes leaving each hour over the last ${series.length} hours, up to ${Math.round(yMax)} an hour: counted, forecast and ${refLabel.toLowerCase()}`}>
        <line x1={PAD.left} x2={W - PAD.right} y1={H - PAD.bottom} y2={H - PAD.bottom} className="spark__axis" />
        <path d={pathFor(series, refKey, yMax)} className="spark__weekly" />
        <path d={pathFor(series, 'actual', yMax)} className="spark__actual" pathLength={1} />
        <path d={pathFor(series, 'gbm_pred', yMax)} className="spark__gbm" pathLength={1} />
        {lastY !== null && <circle cx={lastX} cy={lastY} r={3.5} className="spark__dot" />}
        <text x={PAD.left} y={PAD.top + 2} className="spark__tick">{Math.round(yMax)} an hour</text>
        <text x={PAD.left} y={H - 4} className="spark__tick">{formatHourShort(first.hour_ts)}</text>
        <text x={W - PAD.right} y={H - 4} textAnchor="end" className="spark__tick">{formatHourShort(last.hour_ts)}</text>
      </svg>
      <ul className="spark__key" aria-hidden="true">
        <li><i className="key key--gbm" />Forecast</li>
        <li><i className="key key--actual" />{actualLabel}</li>
        {hasRef && <li><i className="key key--weekly" />{refLabel}</li>}
      </ul>
    </figure>
  )
}
