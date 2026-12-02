import { useLayoutEffect, useRef, useState } from 'react'
import type { CheckStatus, RecordCheck, RecordDay, TrackRecord as Record } from '../../api/types'
import { checkText, slots } from '../../lib/opsText'

const STATUS_WORD: { [k in CheckStatus]: string } = { pass: 'Met', fail: 'Not met', waiting: 'Waiting' }
const BAND = 10 // percent either side: the launch bar for daily totals
const FULL_DAY_HOURS = 20

function StatusIcon({ status }: { status: CheckStatus }) {
  return (
    <svg className="check__icon" data-status={status} viewBox="0 0 20 20" width="20" height="20" aria-hidden="true">
      <circle cx="10" cy="10" r="9" />
      {status === 'pass' && <path d="M6 10.5 8.6 13 14 7.5" />}
      {status === 'fail' && <path d="M7 7l6 6M13 7l-6 6" />}
      {status === 'waiting' && <path d="M10 5.5V10l3 2" />}
    </svg>
  )
}

const shortDay = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })

/** Daily total against the estimated rides, as a bar above or below zero, inside a ±10% band. */
function TotalsStrip({ days, n }: { days: RecordDay[]; n: number }) {
  // drawn at the figure's own pixel width, so the 11px labels stay 11px on a phone
  const box = useRef<HTMLElement>(null)
  const [W, setW] = useState(560)
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(() => setW(Math.max(280, Math.round(el.clientWidth))))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const H = 170, top = 18, bottom = 30, left = 40
  // headroom past the largest miss so its value label fits inside the plot
  const lim = Math.max(30, ...days.map((d) => Math.abs(d.bias_pct ?? 0))) * 1.25
  const y = (v: number) => top + ((lim - v) / (2 * lim)) * (H - top - bottom)
  const step = (W - left) / n
  const bw = Math.min(22, step - 6)
  return (
    <figure className="strip" ref={box}>
      <figcaption className="strip__title">Each day&rsquo;s forecast total against the rides counted, last {n} days</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label="Daily forecast error, in percent. The table below has the same numbers.">
        <rect className="strip__band" x={left} width={W - left} y={y(BAND)} height={y(-BAND) - y(BAND)} />
        {[BAND, 0, -BAND].map((v) => (
          <g key={v}>
            <line className={v === 0 ? 'strip__zero' : 'strip__grid'} x1={left} x2={W} y1={y(v)} y2={y(v)} />
            <text className="strip__tick" x={left - 6} y={y(v) + 4} textAnchor="end">{v > 0 ? `+${v}%` : v < 0 ? `−${-v}%` : '0'}</text>
          </g>
        ))}
        {slots(days, n).map(({ day, rec }, i) => {
          const cx = left + step * i + step / 2
          const label = (n - 1 - i) % 3 === 0 // every third day, counted back from the newest
          if (!rec || rec.bias_pct === null) {
            return (
              <g key={day}>
                <rect className="strip__empty" x={cx - bw / 2} y={y(BAND)} width={bw} height={y(-BAND) - y(BAND)} rx={3} />
                {label && <text className="strip__tick" x={cx} y={H - 6} textAnchor="middle">{shortDay(day)}</text>}
              </g>
            )
          }
          const v = rec.bias_pct
          const out = Math.abs(v) > BAND
          const part = rec.hours < FULL_DAY_HOURS
          const y0 = y(0), y1 = y(v)
          const text = `${shortDay(day)}: forecast ${Math.round(rec.predicted).toLocaleString('en-CA')} against ${Math.round(rec.estimated).toLocaleString('en-CA')} counted, ${v > 0 ? '+' : '−'}${Math.abs(v).toFixed(0)}%${part ? ` (part day, ${rec.hours} hours)` : ''}`
          return (
            <g key={day} className="strip__day" tabIndex={0} aria-label={text} data-out={out || undefined} data-part={part || undefined}>
              <title>{text}</title>
              <rect className="strip__hit" x={cx - step / 2} y={top} width={step} height={H - top - bottom} />
              <rect className="strip__bar" x={cx - bw / 2} y={Math.min(y0, y1)} width={bw} height={Math.max(2, Math.abs(y1 - y0))} rx={3} />
              {out && <text className="strip__value" x={cx} y={v < 0 ? y1 + 14 : y1 - 6} textAnchor="middle">{v > 0 ? '+' : '−'}{Math.abs(v).toFixed(0)}%</text>}
              {label && <text className="strip__tick" x={cx} y={H - 6} textAnchor="middle">{shortDay(day)}</text>}
            </g>
          )
        })}
      </svg>
      <details className="strip__table">
        <summary>Show the numbers</summary>
        <table>
          <thead><tr><th scope="col">Day</th><th scope="col">Hours</th><th scope="col">Forecast</th><th scope="col">Counted</th><th scope="col">Off by</th></tr></thead>
          <tbody>
            {days.map((d) => (
              <tr key={d.day}>
                <th scope="row">{shortDay(d.day)}</th>
                <td className="num">{d.hours}</td>
                <td className="num">{Math.round(d.predicted).toLocaleString('en-CA')}</td>
                <td className="num">{Math.round(d.estimated).toLocaleString('en-CA')}</td>
                <td className="num">{d.bias_pct === null ? '' : `${d.bias_pct > 0 ? '+' : '−'}${Math.abs(d.bias_pct).toFixed(1)}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  )
}

/** Stated chance against how often it happened: dots on the diagonal mean the odds are honest. */
function Calibration({ bins }: { bins: { stated: number; happened: number; n: number }[] }) {
  const S = 96, pad = 4
  const at = (v: number) => pad + v * (S - 2 * pad)
  return (
    <svg className="calib" viewBox={`0 0 ${S} ${S}`} width={S} height={S} role="img"
      aria-label={bins.map((b) => `said ${Math.round(b.stated * 100)}%, happened ${Math.round(b.happened * 100)}%`).join('; ')}>
      <rect className="calib__frame" x={pad} y={pad} width={S - 2 * pad} height={S - 2 * pad} rx={4} />
      <line className="calib__diag" x1={at(0)} y1={at(1)} x2={at(1)} y2={at(0)} />
      {bins.map((b) => (
        <circle key={b.stated} className="calib__dot" cx={at(b.stated)} cy={at(1 - b.happened)} r={4}>
          <title>{`Said ${Math.round(b.stated * 100)}%, happened ${Math.round(b.happened * 100)}% (${b.n.toLocaleString('en-CA')} cases)`}</title>
        </circle>
      ))}
    </svg>
  )
}

function Check({ check }: { check: RecordCheck }) {
  const { title, detail } = checkText(check)
  return (
    <li className="check" data-status={check.status}>
      <StatusIcon status={check.status} />
      <div>
        <p className="check__title">{title} <span className="check__word">{STATUS_WORD[check.status]}</span></p>
        <p className="check__detail">{detail}</p>
      </div>
      {check.id === 'odds_come_true' && check.bins && check.bins.length > 0 && <Calibration bins={check.bins} />}
    </li>
  )
}

export function TrackRecord({ record }: { record: Record }) {
  const n = record.record_days
  const met = record.checks.every((c) => c.status === 'pass')
  return (
    <section className="record" aria-labelledby="record-title">
      <header className="record__head">
        <h2 id="record-title">Track record</h2>
        <p>
          A public launch needs all three for {n} full days. {record.full_days} of {n} so far
          {met ? ', and all three are met today.' : '.'}
        </p>
      </header>
      <ul className="record__checks">
        {record.checks.map((c) => <Check key={c.id} check={c} />)}
      </ul>
      <TotalsStrip days={record.days} n={n} />
    </section>
  )
}
