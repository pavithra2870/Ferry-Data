import { useState } from 'react'
import { api } from '../api.js'
import { Badge, Figure, Loading, Notice } from '../ui.jsx'
import { fieldName } from '../words.js'

const PAGE = 20
const ACTIONS = { insert: ['good', 'New member'], update: ['warn', 'Updates a member'], unchanged: ['plain', 'No change'] }
const FILTERS = [['all', 'All'], ['changed', 'With changes'], ['merged', 'Merged'], ['update', 'Updates']]

const FIELDS = ['first_name', 'last_name', 'phone', 'secondary_phone', 'email', 'join_date', 'date_of_birth', 'status', 'plan']

function changedFields(record) {
  return FIELDS.filter((f) => {
    const before = record.before[f] || []
    return record.after[f] && (f in record.stored || record.typed?.includes(f) || before.some((v) => v !== record.after[f]))
  })
}

function Cell({ record, field }) {
  const after = record.after[field] || ''
  const before = (record.before[field] || []).filter((v) => v !== after)
  const stored = record.stored[field]
  const changed = changedFields(record).includes(field)
  return (
    <td className={`mono diff ${changed ? 'changed' : ''}`}>
      {stored !== undefined && <div className="old">now stored: {stored || '(blank)'}</div>}
      {before.length > 0 && <div className="old">was: {before.join(' / ')}</div>}
      <div>{after}</div>
      {record.typed?.includes(field) && <div className="old">typed by you</div>}
      {field === 'last_name' && record.approved?.includes('required:last_name') && <div className="old">left blank by you</div>}
      {field === 'join_date' && record.approved?.includes('join_date_future') && <div className="old">future date confirmed by you</div>}
      {changed && <span className="sr-only">changed</span>}
    </td>
  )
}

export default function DryRun({ run, busy, act, active }) {
  const [filter, setFilter] = useState('all')
  const [page, setPage] = useState(0)
  const dry = run.dry_run
  if (!dry) {
    return (
      <>
        <h1>Dry run</h1>
        {run.status === 'running' ? <Loading>Applying the plan to a staging area…</Loading> : <p className="empty">There is no dry run yet.</p>}
      </>
    )
  }

  const records = dry.records.filter((r) =>
    filter === 'all' ? true
      : filter === 'changed' ? changedFields(r).length > 0
        : filter === 'merged' ? r.rows.length > 1
          : r.action === 'update')
  const pages = Math.max(1, Math.ceil(records.length / PAGE))
  const visible = records.slice(page * PAGE, (page + 1) * PAGE)
  const rejectedBySource = run.rejected.reduce((all, r) => {
    (all[r.row_key.split(':')[0]] ||= []).push(r)
    return all
  }, {})

  return (
    <>
      <h1>Dry run</h1>
      <div className="figures">
        <Figure value={dry.source_rows} label={run.parent ? 'rows being corrected' : 'source rows'} />
        <Figure value={dry.loaded} label="to load" tone="good" />
        <Figure value={dry.merged} label="merged as duplicates" tone="info" />
        <Figure value={dry.rejected} label="left out" tone="bad" />
      </div>
      <p className="muted">
        {dry.actions.insert} new members, {dry.actions.update} updates to existing members, {dry.actions.unchanged} unchanged.
      </p>
      {run.plan_notes.map((note) => <Notice key={note} title="The plan was revised">{note}</Notice>)}

      {active && (
        <div className="card decide">
          <div className="actions">
            <button className="primary" disabled={busy || !dry.loaded} onClick={() => act(() => api.decision(run.id, 'approve', dry.plan_hash))}>
              Approve load
            </button>
            {!run.parent && <button disabled={busy} onClick={() => act(() => api.decision(run.id, 'edit'))}>Change mapping</button>}
            <button disabled={busy} onClick={() => act(() => api.decision(run.id, 'reanswer'))}>Change answers</button>
            <button
              className="danger"
              disabled={busy}
              onClick={() => window.confirm('Reject this load? The run ends and nothing is written.') && act(() => api.decision(run.id, 'reject'))}
            >
              Reject
            </button>
          </div>
          <p className="muted">
            Approving writes {dry.loaded} members to the new system. You can undo the whole run afterwards.
            The approval covers exactly these rows and this plan.
          </p>
        </div>
      )}

      <h2>Before and after</h2>
      <div className="filters" role="group" aria-label="Filter rows">
        {FILTERS.map(([key, label]) => (
          <button key={key} aria-pressed={filter === key} onClick={() => { setFilter(key); setPage(0) }}>{label}</button>
        ))}
      </div>
      {!visible.length ? <p className="empty">No rows match this filter.</p> : (
        <div className="scroll">
          <table>
            <thead>
              <tr><th>Source rows</th><th>What happens</th>{FIELDS.map((f) => <th key={f}>{fieldName(f)}</th>)}</tr>
            </thead>
            <tbody>
              {visible.map((r) => (
                <tr key={r.rows.join()}>
                  <td className="mono small">{r.rows.join(', ')}</td>
                  <td>
                    <Badge tone={ACTIONS[r.action][0]}>{ACTIONS[r.action][1]}</Badge>
                    {r.rows.length > 1 && <div><Badge tone="info">Merged {r.rows.length} rows</Badge></div>}
                  </td>
                  {FIELDS.map((f) => <Cell key={f} record={r} field={f} />)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="pager">
        <button disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
        <span>Page {Math.min(page + 1, pages)} of {pages}</span>
        <button disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next</button>
      </div>

      <h2>Left out ({run.rejected.length} rows)</h2>
      {run.questions.some((q) => q.type === 'gap' && q.held) && (
        <p>
          Held-back members are listed below. <a href={api.gapSheet(run.id)} download>Download the gap list (CSV)</a> to
          follow up with the gym.
        </p>
      )}
      {!run.rejected.length && <p className="empty">No rows are left out.</p>}
      {Object.entries(rejectedBySource).map(([source, rows]) => (
        <section key={source}>
          <h3 className="mono">{run.source_labels[source]}</h3>
          <div className="scroll">
            <table>
              <thead>
                <tr><th>Row</th><th>Why</th>{Object.keys(rows[0].row).map((c) => <th key={c} className="mono">{c}</th>)}</tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.row_key}>
                    <td className="mono">{r.row_key}</td>
                    <td><Badge tone="bad">Left out</Badge><div>{r.reasons.join(' ')}</div></td>
                    {Object.keys(rows[0].row).map((c) => <td key={c} className="mono">{r.row[c]}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </>
  )
}
