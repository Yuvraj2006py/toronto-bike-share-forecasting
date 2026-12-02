import { StrictMode } from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import App from './App'
import OpsApp from './components/ops/OpsApp'
import './styles.css'

// /ops is the operator view (rebalancing); everything else is the rider app
const isOps = window.location.pathname.replace(/\/+$/, '') === '/ops'
const root = createRoot(document.getElementById('root') as HTMLElement)
// Commit the first frame synchronously so the hero exists before motion.js runs its entrance.
flushSync(() => {
  root.render(
    <StrictMode>
      {isOps ? <OpsApp /> : <App />}
    </StrictMode>,
  )
})
