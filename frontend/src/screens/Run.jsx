import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { Loading, Notice, Status } from '../ui.jsx'
import { STEPS, stepName } from '../words.js'
import DryRun from './DryRun.jsx'
import Load from './Load.jsx'
import Mapping from './Mapping.jsx'
import Questions from './Questions.jsx'
import SidePanel from './SidePanel.jsx'
import Sources from './Sources.jsx'

const NEEDS = {
  mapping: ['Check the column mapping', 'Unsure columns are listed first. Confirming does not write anything.'],
  questions: ['Answer the questions', 'Ferry will not guess these. Answering does not write anything.'],
  dry_run: ['Review the dry run, then decide', '"Approve load" is the only button that writes to the new system.'],
}

export default function Run({ id }) {
  const [run, setRun] = useState(null)
  const [trace, setTrace] = useState(null)
  const [error, setError] = useState('')
  const [view, setView] = useState(null) // a step the user clicked; null follows the run
  const [sending, setSending] = useState(false)
  const timer = useRef()

  const refresh = useCallback(async () => {
    clearTimeout(timer.current)
    try {
      const [next, events] = await Promise.all([api.run(id), api.trace(id)])
      setRun(next)
      setTrace(events)
      setError('')
      if (next.status === 'running') timer.current = setTimeout(refresh, 1000)
    } catch (e) {
      setError(e.message)
    }
  }, [id])

  useEffect(() => {
    refresh()
    return () => clearTimeout(timer.current)
  }, [refresh])

  const stage = run?.stage
  useEffect(() => setView(null), [stage])

  const act = async (call) => {
    setSending(true)
    setError('')
    try {
      await call()
    } catch (e) {
      setError(e.message)
      setSending(false)
      return
    }
    await refresh()
    setSending(false)
  }

  if (!run) {
    return (
      <main>
        {error
          ? <Notice tone="bad" title="Could not open this run" action={<button onClick={refresh}>Try again</button>}>{error}</Notice>
          : <Loading>Opening the run…</Loading>}
      </main>
    )
  }

  const reached = Math.max(0, STEPS.findIndex(([key]) => key === (run.stage === 'inspect' ? 'sources' : run.stage)))
  const shown = view || STEPS[reached][0]
  const busy = sending || run.status === 'running'
  const props = { run, busy, act, error, active: run.status === 'waiting' && run.stage === shown }

  return (
    <div className="layout">
      <main>
        <ol className="stepper" aria-label="Progress">
          {STEPS.map(([key, label], i) => {
            const state = i === reached ? 'current' : i < reached ? 'done' : 'ahead'
            return (
              <li key={key} className={`${state} ${key === shown ? 'shown' : ''}`}>
                <button disabled={i > reached} onClick={() => setView(key)} aria-current={state === 'current' ? 'step' : undefined}>
                  <span className="step-name">{label}</span>
                  <span className="step-state">{state === 'current' ? 'Current' : state === 'done' ? 'Done' : 'Not yet'}</span>
                </button>
              </li>
            )
          })}
        </ol>

        <div className="run-head">
          <Status status={run.status} />
          <span className="muted">Run <span className="mono">{run.id}</span></span>
        </div>

        {run.parent && (
          <Notice title="Corrections run">
            Only the corrected members from <a href={`#/run/${run.parent}`}>run {run.parent}</a> are checked here. That run
            is not changed.
          </Notice>
        )}
        {error && <Notice tone="bad" title="That did not work">{error}</Notice>}
        {run.resumed && <Notice title="This run was resumed">It restarted at: {run.resumed}. Finished steps were not repeated.</Notice>}
        {run.status === 'running' && <Notice title={`Working on: ${stepName(run.stage)}`}>Nothing needs you right now. This page updates by itself.</Notice>}
        {run.status === 'waiting' && NEEDS[run.stage] && <Notice tone="warn" title={NEEDS[run.stage][0]}>{NEEDS[run.stage][1]}</Notice>}
        {(run.status === 'failed' || run.status === 'interrupted') && (
          <Notice
            tone="bad"
            title={run.status === 'failed' ? `The run failed during ${stepName(run.stage)}` : `The run was interrupted during ${stepName(run.stage)}`}
            action={run.can_resume && <button className="primary" disabled={busy} onClick={() => act(() => api.resume(id))}>Resume</button>}
          >
            {run.error || 'The server stopped while this run was working.'}
            {run.can_resume && ' Resume continues from the last finished step. Batches already written are not written again.'}
          </Notice>
        )}
        {run.status === 'rejected' && <Notice tone="bad" title="You rejected this load">Nothing was written. <a href="#/">Start a new run</a> when you are ready.</Notice>}
        {run.status === 'stopped' && <Notice tone="bad" title="You stopped this run">Nothing was written. {run.parent ? <a href={`#/run/${run.parent}`}>Go back to the original run.</a> : <>Fix the source, then <a href="#/">start a new run</a>.</>}</Notice>}

        {shown === 'sources' && <Sources {...props} />}
        {shown === 'mapping' && <Mapping {...props} />}
        {shown === 'questions' && <Questions {...props} />}
        {shown === 'dry_run' && <DryRun {...props} />}
        {shown === 'load' && <Load {...props} />}
      </main>
      <SidePanel run={run} trace={trace} />
    </div>
  )
}
