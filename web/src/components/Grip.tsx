import type { FloatingPanel } from '../lib/useFloatingPanel'

/** The handle that moves a floating panel (or resizes the phone sheet). */
export function Grip({ panel, label }: { panel: FloatingPanel; label: string }) {
  if (panel.mode === 'fixed') return null
  const sheet = panel.mode === 'sheet'
  return (
    <button
      type="button"
      className={sheet ? 'grip grip--sheet' : 'grip'}
      aria-label={sheet ? `Resize ${label}. Up and down arrows change the height.` : `Move ${label}. Arrow keys move it, Home puts it back.`}
      title={sheet ? 'Drag to resize' : 'Drag to move, double-click to put back'}
      {...panel.grip}
    >
      {sheet ? (
        <span className="grip__bar" aria-hidden="true" />
      ) : (
        <svg viewBox="0 0 10 16" width="10" height="16" aria-hidden="true">
          {[3, 8, 13].flatMap((y) => [2, 8].map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.4" fill="currentColor" />))}
        </svg>
      )}
    </button>
  )
}
