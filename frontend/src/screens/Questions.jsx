import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { Loading, Notice, Table } from '../ui.jsx'
import Gaps, { changes, draftOf } from './Gaps.jsx'

export default function Questions({ run, busy, act, active, error }) {
  const [applyAll, setApplyAll] = useState(false)
  const cards = run.questions.filter((q) => q.type !== 'gap')
  const gaps = run.questions.filter((q) => q.type === 'gap')
  const open = cards.filter((q) => !q.answer)
  const answered = cards.filter((q) => q.answer)
  const unfilled = gaps.filter((g) => !g.done)
  const current = active ? open[0] : null
  const filling = active && !open.length && unfilled.length > 0
  const reviewing = active && !open.length && !unfilled.length // "Change answers"
  const label = (q) => q.options.find((o) => o.value === q.answer)?.label || q.answer

  const saved = JSON.stringify(gaps)
  const [draft, setDraft] = useState(() => draftOf(gaps))
  const [selected, setSelected] = useState([])
  const [picked, setPicked] = useState({}) // card answers changed while reviewing
  useEffect(() => {
    setDraft(draftOf(JSON.parse(saved)))
    setSelected([])
    setPicked({})
  }, [saved])

  const similar = current
    ? open.filter((q) => q.id !== current.id && current.similar && q.similar === current.similar)
    : []

  const answer = (value) => {
    const answers = { [current.id]: value }
    if (applyAll) {
      similar
        .filter((q) => q.options.some((o) => o.value === value))
        .forEach((q) => { answers[q.id] = value })
    }
    setApplyAll(false)
    act(() => api.answers(run.id, answers))
  }

  const pending = { ...picked, ...changes(gaps, draft) }
  const save = () => act(() => api.answers(run.id, pending))
  const stop = () => window.confirm('Stop this run? Nothing is written. You can fix the source and start a new run.')
    && act(() => api.answers(run.id, { stop_run: 'stop' }))
  const gapList = <Gaps key={saved} runId={run.id} gaps={gaps} draft={draft} setDraft={setDraft} selected={selected} setSelected={setSelected} />

  const columns = current ? [...new Set(current.examples.flatMap((e) => Object.keys(e)))] : []

  return (
    <>
      <h1>Questions</h1>
      {!run.questions.length && !reviewing && (run.status === 'running'
        ? <Loading>Looking for unclear cases…</Loading>
        : <p className="empty">No questions. {run.parent ? 'The corrections were complete.' : 'Everything in these sources was clear.'}</p>)}

      {current && (
        <article className="card question" key={current.id}>
          <p className="progress-text">Question {answered.length + 1} of {cards.length}</p>
          <progress max={cards.length} value={answered.length} aria-label="Questions answered" />
          <h2>{current.title}</h2>
          <p>{current.detail}</p>
          {current.affected.length > 0 && <p className="muted">{current.affected.length} source rows are affected. Examples:</p>}
          <Table caption="Examples" columns={columns} rows={current.examples} />
          {similar.length > 0 && (
            <label className="check">
              <input type="checkbox" checked={applyAll} onChange={(e) => setApplyAll(e.target.checked)} />
              Apply my answer to {similar.length} similar {similar.length === 1 ? 'question' : 'questions'}
            </label>
          )}
          <div className="answers">
            {current.options.map((o) => (
              <button key={o.value} disabled={busy} onClick={() => answer(o.value)}>{o.label}</button>
            ))}
          </div>
          <p className="muted small">Answering saves your choice. Nothing is written to the new system.</p>
        </article>
      )}

      {reviewing && (
        <>
          <p className="lead">Your saved answers are filled in. Change only what you need, then redo the dry run.</p>
          {cards.map((q) => (
            <article className="card question" key={q.id}>
              <h3>{q.title}</h3>
              <p className="muted small">{q.affected.slice(0, 6).join(', ')}{q.affected.length > 6 ? '…' : ''}</p>
              {q.examples.length > 0 && (
                <details>
                  <summary>Show examples</summary>
                  <Table caption="Examples" columns={[...new Set(q.examples.flatMap((e) => Object.keys(e)))]} rows={q.examples} />
                </details>
              )}
              <div className="answers" role="group" aria-label={q.title}>
                {q.options.map((o) => (
                  <button
                    key={o.value}
                    disabled={busy}
                    aria-pressed={(picked[q.id] || q.answer) === o.value}
                    onClick={() => setPicked({ ...picked, [q.id]: o.value })}
                  >
                    {o.label}
                  </button>
                ))}
              </div>
            </article>
          ))}
        </>
      )}

      {(filling || reviewing) && gaps.length > 0 && (
        <section>
          <h2>Fill the gaps</h2>
          <p className="lead">
            {gaps.length - unfilled.length} of {gaps.length} members are settled. Fill in what the gym tells you, or hold a
            member back. Ferry never makes a value up.
          </p>
          {gapList}
        </section>
      )}

      {(filling || reviewing) && (
        <div className="card decide">
          {error && <Notice tone="bad" title="Not saved">{error}</Notice>}
          <div className="actions">
            <button className="primary" disabled={busy || (filling && !Object.keys(pending).length)} onClick={save}>
              {reviewing ? 'Redo dry run' : 'Save and continue'}
            </button>
            <button className="danger" disabled={busy} onClick={stop}>Stop the run</button>
          </div>
          <p className="muted">
            Saving writes nothing to the new system. You can save some members now and the rest later.
          </p>
        </div>
      )}

      {!active && gaps.length > 0 && (
        <section>
          <h2>Members you filled in or held back</h2>
          <ul>
            {gaps.map((g) => (
              <li key={g.id}>
                {g.title} <span className="muted small mono">{g.detail}</span>: {g.held ? 'held back' : 'filled in'}
              </li>
            ))}
          </ul>
        </section>
      )}

      {!reviewing && answered.length > 0 && (
        <section>
          <h2>Your answers</h2>
          <div className="scroll">
            <table>
              <thead><tr><th>Question</th><th>About</th><th>Answer</th></tr></thead>
              <tbody>
                {answered.map((q) => (
                  <tr key={q.id}>
                    <td>{q.title}</td>
                    <td className="mono small">{q.affected.slice(0, 4).join(', ')}{q.affected.length > 4 ? '…' : ''}</td>
                    <td>{label(q)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">To change an answer, use "Change answers" on the dry run screen.</p>
        </section>
      )}
    </>
  )
}
