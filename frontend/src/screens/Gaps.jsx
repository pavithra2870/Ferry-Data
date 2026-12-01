// Members with a missing or unusable value: fill them in, or hold them back.
// Nothing is sent until the person saves, and Ferry never pre-fills a value.
import { useState } from 'react'
import { api } from '../api.js'
import { Badge, Notice } from '../ui.jsx'
import { fieldName } from '../words.js'

const title = (text) => text.charAt(0).toUpperCase() + text.slice(1)
const BLANK = '!blank'
const membersOf = (gap) => gap.id.slice('gap:'.length)
const blankLabel = (field) => (field === 'last_name' ? 'They have no last name' : `Load without a ${fieldName(field)}`)

export function draftOf(gaps) {
  return Object.fromEntries(gaps.map((g) => [g.id, {
    values: Object.fromEntries(g.problems.map((p) => [p.field, p.answer])),
    keep: g.kept,
    hold: g.held,
  }]))
}

// Only what differs from what is already saved. An empty value takes an earlier answer back.
export function changes(gaps, draft) {
  const out = {}
  gaps.forEach((g) => {
    const d = draft[g.id]
    if (!d) return
    const rows = membersOf(g)
    if (d.hold !== g.held) out[`hold:${rows}`] = d.hold ? '!hold' : ''
    if (d.keep !== g.kept) out[`keep:${rows}`] = d.keep ? '!keep' : ''
    g.problems.forEach((p) => {
      const value = (d.values[p.field] || '').trim()
      if (value !== p.answer) out[`fix:${p.field}:${rows}`] = value
    })
  })
  return out
}

// What a filled spreadsheet says, laid over the draft. Nothing is saved until the person saves.
function withSheet(draft, members) {
  const next = { ...draft }
  Object.entries(members).forEach(([id, sheet]) => {
    if (!next[id]) return
    next[id] = {
      values: { ...next[id].values, ...sheet.values },
      keep: sheet.keep || next[id].keep,
      hold: sheet.hold,
    }
  })
  return next
}

function Sheet({ runId, setDraft, onRead }) {
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')

  const upload = async (event) => {
    const file = event.target.files[0]
    event.target.value = ''
    if (!file) return
    setError('')
    setResult(null)
    try {
      const read = await api.readGaps(runId, await file.text())
      setDraft((d) => withSheet(d, read.members))
      onRead(Object.keys(read.members))
      setResult(read)
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <div className="card">
      <h3>Ask the gym with a spreadsheet</h3>
      <p className="muted">
        Download the list, send it to the gym, and upload it when they have filled in the "answer" column. It holds member
        names and phone numbers, so share it carefully.
      </p>
      <div className="actions">
        <a className="button" href={api.gapSheet(runId)} download>Download list (CSV)</a>
        <label className="button file">
          Upload filled list
          <input type="file" accept=".csv,text/csv" onChange={upload} />
        </label>
      </div>
      {error && <Notice tone="bad" title="Could not read that file">{error}</Notice>}
      {result && (
        <Notice tone={result.problems.length ? 'warn' : 'info'} title={`Answers read: ${result.answers}. Nothing is saved yet.`}>
          Check the members marked "From spreadsheet" below, then save.
        </Notice>
      )}
      {result?.problems.length > 0 && (
        <>
          <p><strong>Lines not used: {result.problems.length}</strong></p>
          <ul>{result.problems.map((p) => <li key={p}>{p}</li>)}</ul>
        </>
      )}
    </div>
  )
}

function Field({ gap, problem, entry, update }) {
  const value = entry.values[problem.field] || ''
  const blank = value === BLANK
  const set = (next) => update({ values: { ...entry.values, [problem.field]: next } })
  const name = `${title(fieldName(problem.field))} for ${gap.title}, ${gap.detail}`
  const input = { 'aria-label': name, disabled: entry.hold || blank, value: blank ? '' : value, onChange: (e) => set(e.target.value) }

  return (
    <div className="gap-field">
      <div>
        <strong>{title(fieldName(problem.field))}</strong>
        <div className="muted small">{problem.message}</div>
        {problem.value && <div className="muted small">Source says: <span className="mono">{problem.value}</span></div>}
      </div>
      <div className="gap-input">
        {problem.type === 'category' ? (
          <select {...input}>
            <option value="">Choose…</option>
            {problem.allowed.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
        ) : (
          <input {...input} type={problem.type === 'date' ? 'date' : 'text'} placeholder={problem.type === 'phone' ? '10 digits' : ''} />
        )}
        {problem.choices.includes('blank') && (
          <label>
            <input type="checkbox" disabled={entry.hold} checked={blank} onChange={(e) => set(e.target.checked ? BLANK : '')} />
            {blankLabel(problem.field)}
          </label>
        )}
        {problem.choices.includes('keep') && (
          <label>
            <input type="checkbox" disabled={entry.hold} checked={entry.keep} onChange={(e) => update({ keep: e.target.checked })} />
            The date is correct, they start later
          </label>
        )}
      </div>
    </div>
  )
}

function state(gap, entry) {
  if (entry.hold) return ['bad', 'Held back']
  if (gap.done) return ['good', 'Ready']
  return ['warn', 'Needs you']
}

export default function Gaps({ runId, gaps, draft, setDraft, selected, setSelected }) {
  const [fromSheet, setFromSheet] = useState([])
  const update = (id, patch) => setDraft((d) => ({ ...d, [id]: { ...d[id], ...patch } }))
  const chosen = gaps.filter((g) => selected.includes(g.id))

  // Apply one choice to every selected member it fits.
  const bulk = (fits, patch) => setDraft((d) => {
    const next = { ...d }
    chosen.filter(fits).forEach((g) => { next[g.id] = { ...next[g.id], ...patch(g, next[g.id]) } })
    return next
  })
  const has = (field, choice) => (g) => g.problems.some((p) => p.field === field && (!choice || p.choices.includes(choice)))
  const setValue = (field, value) => (g, entry) => ({ hold: false, values: { ...entry.values, [field]: value } })
  const statuses = gaps.flatMap((g) => g.problems).find((p) => p.field === 'status')?.allowed || []

  return (
    <>
      <Sheet runId={runId} setDraft={setDraft} onRead={setFromSheet} />
      <div className="actions bulk" role="group" aria-label="Apply to selected members">
        <label className="check">
          <input
            type="checkbox"
            checked={selected.length === gaps.length}
            onChange={(e) => setSelected(e.target.checked ? gaps.map((g) => g.id) : [])}
          />
          Select all
        </label>
        <span className="muted">{chosen.length} selected:</span>
        {statuses.length > 0 && (
          <select
            aria-label="Set status for selected members"
            value=""
            disabled={!chosen.some(has('status'))}
            onChange={(e) => bulk(has('status'), setValue('status', e.target.value))}
          >
            <option value="">Set status…</option>
            {statuses.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
        )}
        <button disabled={!chosen.some(has('last_name', 'blank'))} onClick={() => bulk(has('last_name', 'blank'), setValue('last_name', BLANK))}>
          No last name
        </button>
        <button disabled={!chosen.some(has('join_date', 'keep'))} onClick={() => bulk(has('join_date', 'keep'), () => ({ hold: false, keep: true }))}>
          Later join date is correct
        </button>
        <button disabled={!chosen.length} onClick={() => bulk(() => true, () => ({ hold: true }))}>Hold back</button>
      </div>

      <ul className="gaps">
        {gaps.map((g) => {
          const entry = draft[g.id]
          if (!entry) return null
          const [tone, text] = state(g, entry)
          const phone = g.examples[0]?.phone
          return (
            <li key={g.id} className="card">
              <div className="gap-head">
                <label className="check">
                  <input
                    type="checkbox"
                    checked={selected.includes(g.id)}
                    onChange={(e) => setSelected(e.target.checked ? [...selected, g.id] : selected.filter((id) => id !== g.id))}
                  />
                  <strong>{g.title}</strong>
                </label>
                <span className="muted small mono">{g.detail}{phone ? ` · ${phone}` : ''}</span>
                <Badge tone={tone}>{text}</Badge>
                {fromSheet.includes(g.id) && <Badge tone="info">From spreadsheet</Badge>}
              </div>
              {g.problems.map((p) => <Field key={p.field} gap={g} problem={p} entry={entry} update={(patch) => update(g.id, patch)} />)}
              <label className="check">
                <input type="checkbox" checked={entry.hold} onChange={(e) => update(g.id, { hold: e.target.checked })} />
                Hold this member back (not loaded)
              </label>
            </li>
          )
        })}
      </ul>
    </>
  )
}
