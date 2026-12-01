import { Loading, Table } from '../ui.jsx'

export default function Sources({ run }) {
  const sources = Object.entries(run.profiles)
  return (
    <>
      <h1>Sources</h1>
      {!sources.length && (run.status === 'running'
        ? <Loading>Reading the sources…</Loading>
        : <p className="empty">The sources have not been read yet.</p>)}
      {sources.map(([id, profile]) => (
        <section key={id}>
          <h2><span className="mono">{run.source_labels[id]}</span></h2>
          <p className="muted">
            {profile.rows} rows · {profile.columns.length} columns · {profile.duplicate_phones} phone numbers used more than once
          </p>
          <Table caption={`Sample rows from ${run.source_labels[id]}`} columns={profile.columns} rows={profile.sample} />
        </section>
      ))}
    </>
  )
}
