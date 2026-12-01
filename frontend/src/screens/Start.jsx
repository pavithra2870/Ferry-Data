import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { Loading, Notice, Table } from '../ui.jsx'

export default function Start({ open }) {
  const [datasets, setDatasets] = useState(null)
  const [choice, setChoice] = useState({ dataset: '', table: '', file: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const pick = (list, id) => {
    const found = list.find((d) => d.id === id)
    if (!found) return
    const table = [...found.tables].sort((a, b) => b.rows - a.rows)[0]?.name || ''
    setChoice({ dataset: id, table, file: found.files[0]?.name || '' })
  }

  const load = () => {
    setError('')
    api.sources().then((data) => {
      setDatasets(data.datasets)
      if (data.datasets.length) pick(data.datasets, data.datasets[0].id)
    }).catch((e) => setError(e.message))
  }

  useEffect(load, [])

  if (error && !datasets) {
    return <Notice tone="bad" title="Could not list the sources" action={<button onClick={load}>Try again</button>}>{error}</Notice>
  }
  if (!datasets) return <Loading>Looking for sources…</Loading>
  if (!datasets.length) {
    return <Notice tone="warn" title="No sources found">Create the test data with "python -m ferry.datagen", then reload this page.</Notice>
  }

  const current = datasets.find((d) => d.id === choice.dataset)
  const table = current?.tables.find((t) => t.name === choice.table)
  const file = current?.files.find((f) => f.name === choice.file)

  const start = async () => {
    setBusy(true)
    setError('')
    try {
      open((await api.start(choice)).id)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <>
      <h1>Start a run</h1>
      <p className="lead">Pick one old database table and one CSV file. Ferry reads them and proposes a plan. Nothing is written until you approve it.</p>
      <div className="card form">
        <label>Data set
          <select value={choice.dataset} onChange={(e) => pick(datasets, e.target.value)}>
            {datasets.map((d) => <option key={d.id} value={d.id}>{d.id}</option>)}
          </select>
        </label>
        <label>Database table
          <select value={choice.table} onChange={(e) => setChoice({ ...choice, table: e.target.value })}>
            {current?.tables.map((t) => <option key={t.name} value={t.name}>{t.name} ({t.rows} rows)</option>)}
          </select>
        </label>
        <label>CSV file
          <select value={choice.file} onChange={(e) => setChoice({ ...choice, file: e.target.value })}>
            {current?.files.map((f) => <option key={f.name} value={f.name}>{f.name} ({f.rows} rows)</option>)}
          </select>
        </label>
        <button className="primary" onClick={start} disabled={busy || !table || !file}>
          {busy ? 'Starting…' : 'Start run'}
        </button>
      </div>
      {error && <Notice tone="bad" title="The run did not start">{error}</Notice>}
      {[table, file].filter(Boolean).map((source) => (
        <section key={source.name}>
          <h2><span className="mono">{source.name}</span> · {source.rows} rows</h2>
          <Table caption={`Sample rows from ${source.name}`} columns={source.columns} rows={source.sample} />
        </section>
      ))}
    </>
  )
}
