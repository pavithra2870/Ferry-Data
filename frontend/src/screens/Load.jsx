import { useState } from 'react'
import { api } from '../api.js'
import { Figure, Notice } from '../ui.jsx'
import { costText } from '../words.js'
import Corrections from './Corrections.jsx'

const DOWNLOADS = {
  'left-out': ['Left-out rows', 'Rows that were not loaded, and why. Send it to the gym to follow up.'],
  members: ['Loaded members', 'Each member sent to the new system, marked new or updated.'],
  report: ['Run report', 'The counts, the count check and when you approved.'],
}

export default function Load({ run, busy, act }) {
  const [confirming, setConfirming] = useState(false)
  const { done, total } = run.load
  const report = run.report

  return (
    <>
      <h1>Load</h1>
      <section>
        <p>{done} of {total} batches written.</p>
        <progress max={total || 1} value={done} aria-label="Batches written" />
      </section>

      {run.status === 'undone' && (
        <Notice tone="good" title="This run was undone">Everything it wrote has been removed or restored to its earlier value.</Notice>
      )}

      {report ? (
        <>
          <Notice tone={report.passed ? 'good' : 'bad'} title={report.passed ? 'Count check passed' : 'Count check failed'}>
            {report.source_rows} source rows = {report.loaded} loaded + {report.merged} merged + {report.rejected} left out
            {report.gap ? `, with a gap of ${report.gap}. Undo this run and check the sources.` : '.'}
          </Notice>
          <h2>Run report</h2>
          <div className="figures">
            <Figure value={report.inserted} label="new members" tone="good" />
            <Figure value={report.updated} label="members updated" tone="info" />
            <Figure value={report.merged} label="rows merged" />
            <Figure value={report.rejected} label="rows left out" tone="bad" />
          </div>
          <p className="muted">
            Model time and tokens: {run.usage.tokens_in + run.usage.tokens_out} tokens, {run.usage.seconds} s of work, cost: {costText(run.usage)}.
          </p>
        </>
      ) : (
        <p className="empty">The count check appears here when every batch is written.</p>
      )}

      {run.corrections && <Corrections run={run} />}

      {run.downloads?.length > 0 && (
        <section>
          <h2>Downloads</h2>
          <ul className="downloads">
            {run.downloads.map((kind) => (
              <li key={kind}>
                <a className="button" href={api.download(run.id, kind)} download>{DOWNLOADS[kind][0]} (CSV)</a>
                <span className="muted">{DOWNLOADS[kind][1]}</span>
              </li>
            ))}
          </ul>
          <p className="muted small">
            These open in Excel or any spreadsheet. The first two hold members' personal details, so share them with care.
          </p>
        </section>
      )}

      {run.can_undo && !confirming && (
        <div className="actions">
          <button className="danger" disabled={busy} onClick={() => setConfirming(true)}>Undo run</button>
          <span className="muted">Reverses everything this run wrote. You will be asked to confirm.</span>
        </div>
      )}
      {run.can_undo && confirming && (
        <div className="card confirm" role="alertdialog" aria-labelledby="undo-title">
          <h2 id="undo-title">Undo this run?</h2>
          <p>Members this run added are removed. Members it updated get their earlier values back.</p>
          <div className="actions">
            <button autoFocus onClick={() => setConfirming(false)}>Keep the data</button>
            <button className="primary" disabled={busy} onClick={() => { setConfirming(false); act(() => api.undo(run.id)) }}>
              Yes, undo the run
            </button>
          </div>
        </div>
      )}
    </>
  )
}
