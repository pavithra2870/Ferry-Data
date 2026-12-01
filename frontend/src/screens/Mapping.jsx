import { useMemo, useState } from 'react'
import { api } from '../api.js'
import { Badge, Loading, Notice } from '../ui.jsx'
import ValueMatches, { matchKey } from './ValueMatches.jsx'

const SURE = 0.9

const unsure = (m) => m.origin !== 'user' && (m.confidence < SURE || (m.remembered && m.remembered !== m.target))

export default function Mapping({ run, busy, act, active }) {
  const [edits, setEdits] = useState({})
  const [choices, setChoices] = useState({})
  const rows = useMemo(
    () => [...run.mapping].sort((a, b) => unsure(b) - unsure(a) || a.confidence - b.confidence),
    [run.mapping],
  )
  if (!rows.length) {
    return (
      <>
        <h1>Mapping</h1>
        {run.status === 'running' ? <Loading>Asking the model to propose a mapping…</Loading> : <p className="empty">No mapping yet.</p>}
      </>
    )
  }

  const key = (m) => `${m.source}.${m.column}`
  const target = (m) => (key(m) in edits ? edits[key(m)] : m.target || '')
  const used = new Set(rows.flatMap((m) => (target(m) === 'full_name' ? ['first_name', 'last_name'] : [target(m)])))
  const missing = run.fields.filter((f) => f.required && !used.has(f.value))
  const filled = (value) => (value === 'full_name' ? ['first_name', 'last_name'] : value ? [value] : [])
  const clashes = Object.entries(
    rows.reduce((all, m) => {
      filled(target(m)).forEach((field) => { all[`${m.source}:${field}`] = (all[`${m.source}:${field}`] || 0) + 1 })
      return all
    }, {}),
  ).filter(([, n]) => n > 1).map(([k]) => k.split(':'))

  // A column given a different field loses its value matches: Ferry asks about those words instead.
  const moved = new Set(rows.filter((m) => target(m) !== (m.target || '')).map(key))
  const matches = run.value_matches.filter((v) => !moved.has(`${v.source}.${v.column}`))

  const confirm = () => act(() => api.mapping(run.id,
    rows.filter((m) => key(m) in edits).map((m) => ({ source: m.source, column: m.column, target: edits[key(m)] || null })),
    matches.filter((v) => matchKey(v) in choices)
      .map((v) => ({ source: v.source, column: v.column, value: v.value, becomes: choices[matchKey(v)] || null }))))

  return (
    <>
      <h1>Mapping</h1>
      {missing.length > 0 && (
        <Notice tone="warn" title="Some required fields have no column">
          {missing.map((f) => f.label).join(', ')}. Rows would be rejected unless you map them.
        </Notice>
      )}
      {clashes.length > 0 && (
        <Notice tone="warn" title="Two columns point at the same field">
          {clashes.map(([source, field]) => `${field.replaceAll('_', ' ')} (${run.source_labels[source]})`).join(', ')}. Change one of them.
        </Notice>
      )}
      <div className="scroll">
        <table>
          <thead>
            <tr><th>Old column</th><th>Samples</th><th>New field</th><th>Confidence</th><th>Reason</th></tr>
          </thead>
          <tbody>
            {rows.map((m) => (
              <tr key={key(m)} className={unsure(m) ? 'attention' : ''}>
                <td>
                  <span className="mono">{m.column}</span>
                  <div className="muted small">{run.source_labels[m.source]}</div>
                </td>
                <td className="mono samples">{m.samples.map((s, i) => <div key={i}>{s}</div>)}</td>
                <td>
                  <select
                    aria-label={`New field for ${m.column}`}
                    value={target(m)}
                    disabled={!active || busy}
                    onChange={(e) => setEdits({ ...edits, [key(m)]: e.target.value })}
                  >
                    <option value="">Do not copy</option>
                    {run.fields.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
                  </select>
                </td>
                <td>
                  {m.origin === 'user'
                    ? <Badge tone="good">Your choice</Badge>
                    : <Badge tone={unsure(m) ? 'warn' : 'good'}>{unsure(m) ? 'Check' : 'Sure'} · {Math.round(m.confidence * 100)}%</Badge>}
                </td>
                <td>
                  {m.reason}
                  {m.remembered && (
                    <div className="muted small">
                      You approved this before: {m.remembered.replaceAll('_', ' ')}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ValueMatches
        matches={matches}
        labels={run.source_labels}
        choices={choices}
        setChoices={setChoices}
        disabled={!active || busy}
        moved={moved.size > 0}
      />
      {active && (
        <div className="actions">
          <button className="primary" disabled={busy || clashes.length > 0} onClick={confirm}>
            {busy ? 'Saving…' : 'Confirm mapping'}
          </button>
          <span className="muted">Next: Ferry looks for unclear cases. Nothing is written.</span>
        </div>
      )}
    </>
  )
}
