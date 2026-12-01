export type View = 'near' | 'dropoff' | 'explore'

const VIEWS: { id: View; label: string }[] = [
  { id: 'near', label: 'Get a bike' },
  { id: 'dropoff', label: 'Drop off' },
  { id: 'explore', label: 'Explore the city' },
]

export function TopBar({ view, onView }: { view: View; onView: (v: View) => void }) {
  return (
    <header className="topbar">
      <a className="topbar__brand" href="/" onClick={(e) => { e.preventDefault(); onView('near') }}>
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <circle cx="6" cy="16" r="4.2" fill="none" stroke="currentColor" strokeWidth="2" />
          <circle cx="18" cy="16" r="4.2" fill="none" stroke="currentColor" strokeWidth="2" />
          <path d="M6 16 10 8h6l2 8M9 8h3" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span>Toronto bikes, next hour</span>
      </a>
      <nav className="view-tabs" aria-label="What you want to do">
        {VIEWS.map((v) => (
          <button key={v.id} type="button" aria-current={view === v.id ? 'page' : undefined} onClick={() => onView(v.id)}>
            {v.label}
          </button>
        ))}
      </nav>
    </header>
  )
}
