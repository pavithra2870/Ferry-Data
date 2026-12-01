import { Badge } from '../ui.jsx'
import { fieldName } from '../words.js'

export const matchKey = (v) => JSON.stringify([v.source, v.column, v.value])

const capital = (word) => word.charAt(0).toUpperCase() + word.slice(1)

export default function ValueMatches({ matches, labels, choices, setChoices, disabled, moved }) {
  if (!matches.length && !moved) return null
  const becomes = (v) => (matchKey(v) in choices ? choices[matchKey(v)] : v.becomes || '')
  return (
    <section>
      <h2>Value matches</h2>
      <p className="lead">
        What each old status and plan word will become. Check every line: Ferry cannot tell a guess from a sure match.
        If you do not know what a word means, choose "Not sure, ask me".
      </p>
      {moved && <p className="muted">For a column you have just moved, Ferry will ask about its words after you confirm.</p>}
      {matches.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr><th>Old value</th><th>Old column</th><th>Rows</th><th>New field</th><th>Becomes</th></tr>
            </thead>
            <tbody>
              {matches.map((v) => (
                <tr key={matchKey(v)} className={becomes(v) ? '' : 'attention'}>
                  <td className="mono">{v.value}</td>
                  <td><span className="mono">{v.column}</span><div className="muted small">{labels[v.source]}</div></td>
                  <td>{v.rows}</td>
                  <td>{fieldName(v.field)}</td>
                  <td>
                    <select
                      aria-label={`${v.value} in ${v.column} becomes`}
                      value={becomes(v)}
                      disabled={disabled}
                      onChange={(e) => setChoices({ ...choices, [matchKey(v)]: e.target.value })}
                    >
                      {!v.same_word && <option value="">Not sure, ask me</option>}
                      {v.allowed.map((a) => <option key={a} value={a}>{capital(a)}</option>)}
                    </select>
                    {!becomes(v) && <> <Badge tone="warn">Will ask you</Badge></>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
