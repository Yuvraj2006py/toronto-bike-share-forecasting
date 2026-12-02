import { useEffect, useRef } from 'react'
import type { OpsList as List } from '../../api/types'
import type { Side } from '../../lib/opsText'
import { moveLabel, riders, whenLabel } from '../../lib/opsText'
import { reducedMotion } from '../../lib/basemap'
import { plural } from '../../lib/riderText'

interface Props {
  side: Side
  list: List | undefined
  asOf: string | undefined
  selected: number | null
  onSelect: (id: number | null) => void
}

/** One side of the board: the stations in dispatch order, the most riders turned away first. */
export function OpsList({ side, list, asOf, selected, onSelect }: Props) {
  const rowRefs = useRef(new Map<number, HTMLButtonElement>())
  const title = side === 'bikes' ? 'Needs bikes' : 'Needs space'

  // a station picked on the map scrolls into view here
  useEffect(() => {
    if (selected === null) return
    rowRefs.current.get(selected)?.scrollIntoView({ block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth' })
  }, [selected])

  const shown = list?.stations.length ?? 0
  return (
    <section className="ops-list" data-side={side} aria-labelledby={`ops-${side}`}>
      <header className="ops-list__head">
        <h2 id={`ops-${side}`}>{title}</h2>
        {list && (
          <p className="ops-list__sum">
            {list.count === 0
              ? side === 'bikes' ? 'Every station should keep a bike this hour.' : 'Every station should keep a free dock this hour.'
              : `${side === 'bikes' ? 'Bring' : 'Clear'} ${plural(list.move, 'bike')} across ${plural(list.count, 'station')}.`}
          </p>
        )}
      </header>
      {list && shown > 0 && (
        <ol className="ops-list__rows">
          {list.stations.map((s, i) => {
            const stock = side === 'bikes' ? `${s.bikes} of ${s.bikes + s.docks} bikes` : `${s.docks} of ${s.bikes + s.docks} docks free`
            const away = side === 'bikes' ? s.turned_away_pickup : s.turned_away_dropoff
            return (
              <li key={s.id}>
                <button
                  type="button"
                  className="ops-row"
                  aria-pressed={selected === s.id}
                  ref={(el) => { if (el) rowRefs.current.set(s.id, el); else rowRefs.current.delete(s.id) }}
                  onClick={() => onSelect(selected === s.id ? null : s.id)}
                >
                  <span className="ops-row__rank num" aria-hidden="true">{i + 1}</span>
                  <span className="ops-row__name">{s.name}</span>
                  <span className="ops-row__move">{moveLabel(s, side)}</span>
                  <span className="ops-row__meta">
                    <span className="num">{stock}</span>
                    <span>{asOf ? whenLabel(s, side, asOf) : ''}</span>
                    <span className="num">{riders(away)} turned away</span>
                  </span>
                </button>
              </li>
            )
          })}
        </ol>
      )}
      {list && list.count > shown && (
        <p className="ops-list__more">{plural(list.count - shown, 'more station')} with fewer riders at stake.</p>
      )}
    </section>
  )
}
