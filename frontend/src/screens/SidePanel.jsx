import { useState } from 'react'
import { Badge } from '../ui.jsx'
import { costText } from '../words.js'

const KINDS = { step: 'Step', tool: 'Tool', model: 'Model', user: 'You' }

export default function SidePanel({ run, trace }) {
  const [open, setOpen] = useState(window.innerWidth > 1100)
  const events = trace?.events || []
  const latest = events[events.length - 1]
  const usage = trace?.usage || run.usage

  return (
    <aside className={`side ${open ? 'open' : 'closed'}`} aria-label="Agent activity">
      <button className="toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? 'Hide activity' : 'Activity'}
      </button>
      {open && (
        <>
          <h2>Agent activity</h2>
          <dl>
            <dt>Now</dt><dd>{run.status === 'running' ? latest?.label || 'Starting' : 'Not working'}</dd>
            <dt>Time worked</dt><dd>{usage.seconds} s</dd>
            <dt>Model tokens</dt><dd>{usage.tokens_in + usage.tokens_out}</dd>
            <dt>Cost</dt><dd>{costText(usage)}</dd>
            <dt>Model</dt><dd className="mono small">{run.model}</dd>
          </dl>
          {!events.length ? <p className="empty">No activity yet.</p> : (
            <ol className="trace">
              {[...events].reverse().map((e) => (
                <li key={e.seq}>
                  <span className="kind">{KINDS[e.kind] || e.kind}</span>
                  <span>{e.label}</span>
                  <span className="muted small">
                    {e.ms ? `${(e.ms / 1000).toFixed(1)} s` : ''}{e.tokens ? ` · ${e.tokens} tokens` : ''}
                  </span>
                  {e.status === 'error' && <Badge tone="bad">Failed</Badge>}
                </li>
              ))}
            </ol>
          )}
        </>
      )}
    </aside>
  )
}
