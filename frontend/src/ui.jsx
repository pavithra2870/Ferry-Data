import { statusOf } from './words.js'

export function Badge({ tone, children }) {
  return <span className={`badge ${tone}`}>{children}</span>
}

export function Status({ status }) {
  const [tone, label] = statusOf(status)
  return <Badge tone={tone}>{label}</Badge>
}

export function Notice({ tone = 'info', title, children, action }) {
  return (
    <div className={`notice ${tone}`} role={tone === 'bad' ? 'alert' : 'status'}>
      <div>
        <strong>{title}</strong>
        {children && <p>{children}</p>}
      </div>
      {action}
    </div>
  )
}

export function Loading({ children = 'Loading…' }) {
  return <p className="loading" role="status">{children}</p>
}

export function Figure({ value, label, tone = '' }) {
  return (
    <div className={`figure ${tone}`}>
      <span className="number">{value}</span>
      <span>{label}</span>
    </div>
  )
}

export function Table({ columns, rows, caption, mono = true }) {
  if (!rows.length) return <p className="empty">Nothing to show.</p>
  return (
    <div className="scroll" tabIndex={0} role="region" aria-label={caption}>
      <table>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>{columns.map((c) => <th key={c} scope="col" className="mono">{c}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>{columns.map((c) => <td key={c} className={mono ? 'mono' : ''}>{row[c] ?? ''}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
