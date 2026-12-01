// A finished run: send the gym the left-out members, upload what they send back, and check it
// in a small follow-up run. Uploading writes nothing.
import { useState } from 'react'
import { api } from '../api.js'
import { Notice, Status } from '../ui.jsx'

const count = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

export default function Corrections({ run }) {
  const { members, rows_left_out: left, other_rows: other, followups } = run.corrections
  const [sheet, setSheet] = useState(null) // { text, read }
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const attempt = async (work) => {
    setError('')
    setBusy(true)
    try {
      await work()
    } catch (e) {
      setError(e.message)
    }
    setBusy(false)
  }

  const upload = (event) => {
    const file = event.target.files[0]
    event.target.value = ''
    if (!file) return
    setSheet(null)
    attempt(async () => {
      const text = await file.text()
      setSheet({ text, read: await api.readCorrections(run.id, text) })
    })
  }

  const start = () => attempt(async () => {
    const { id } = await api.addCorrections(run.id, sheet.text)
    window.location.hash = `#/run/${id}`
  })

  return (
    <section>
      <h2>Add corrections</h2>
      {members > 0 ? (
        <>
          <p>
            {count(left, 'source row')} still left out. {count(members, 'member')} can be corrected with a sheet.
            {other > 0 && ` ${count(other, 'row')} cannot: they were left out by an answer or a clash, not a missing value.`}
          </p>
          <div className="actions">
            <a className="button" href={api.correctionsSheet(run.id)} download>Sheet to send the gym (CSV)</a>
            <label className="button file">
              Upload corrected sheet
              <input type="file" accept=".csv,text/csv" disabled={busy} onChange={upload} />
            </label>
          </div>
          <p className="muted small">
            The gym fills in the "answer" column. The sheet holds names and phone numbers, so share it carefully.
          </p>
        </>
      ) : <p>No left-out members are waiting for a correction.</p>}

      {error && <Notice tone="bad" title="Could not use that sheet">{error}</Notice>}

      {sheet && (
        <div className="card">
          <h3>{count(sheet.read.members.length, 'member')} to check. Nothing is saved yet.</h3>
          {sheet.read.members.length > 0 && <p>{sheet.read.members.join(', ')}</p>}
          {sheet.read.problems.length > 0 && (
            <>
              <p><strong>Lines not used: {sheet.read.problems.length}</strong></p>
              <ul>{sheet.read.problems.map((p) => <li key={p}>{p}</li>)}</ul>
            </>
          )}
          <div className="actions">
            <button className="primary" disabled={busy || !sheet.read.members.length} onClick={start}>
              Check these corrections
            </button>
            <button disabled={busy} onClick={() => setSheet(null)}>Cancel</button>
          </div>
          <p className="muted">This shows a dry run first. Nothing is written until you approve it.</p>
        </div>
      )}

      {followups.length > 0 && (
        <>
          <h3>Corrections runs</h3>
          <ul className="downloads">
            {followups.map((f) => (
              <li key={f.id}>
                <a className="mono" href={`#/run/${f.id}`}>{f.id}</a>
                <Status status={f.status} />
                {f.status === 'done' && <span className="muted">{count(f.loaded, 'member')} written</span>}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
