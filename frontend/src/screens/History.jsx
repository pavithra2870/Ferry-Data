import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { Loading, Notice, Status } from '../ui.jsx'
import { costText, stepName, when } from '../words.js'

export default function History({ open }) {
  const [runs, setRuns] = useState(null)
  const [error, setError] = useState('')

  const load = () => {
    setError('')
    api.runs().then((d) => setRuns(d.runs)).catch((e) => setError(e.message))
  }
  useEffect(load, [])

  if (error) return <Notice tone="bad" title="Could not load the history" action={<button onClick={load}>Try again</button>}>{error}</Notice>
  if (!runs) return <Loading />

  return (
    <>
      <h1>Run history</h1>
      {!runs.length ? (
        <p className="empty">No runs yet. <a href="#/">Start the first one.</a></p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Started</th><th>Sources</th><th>Status</th><th>Step</th><th>Count check</th>
                <th>Tokens</th><th>Cost</th><th><span className="sr-only">Open</span></th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id}>
                  <td>{when(r.created)}</td>
                  <td className="mono">
                    {r.sources.join(' + ')}
                    {r.parent && <div className="muted small">Corrections for {r.parent}</div>}
                  </td>
                  <td><Status status={r.status} /></td>
                  <td>{stepName(r.stage)}</td>
                  <td>{r.report ? `${r.report.passed ? 'Passed' : 'Failed'}: ${r.report.source_rows} = ${r.report.loaded} + ${r.report.merged} + ${r.report.rejected}` : '—'}</td>
                  <td>{r.usage.tokens_in + r.usage.tokens_out}</td>
                  <td>{costText(r.usage)}</td>
                  <td><button onClick={() => open(r.id)}>Open</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
