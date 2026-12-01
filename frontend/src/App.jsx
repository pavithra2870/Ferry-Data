import { useEffect, useState } from 'react'
import History from './screens/History.jsx'
import Run from './screens/Run.jsx'
import Start from './screens/Start.jsx'

const read = () => window.location.hash.replace(/^#\/?/, '')

export default function App() {
  const [path, setPath] = useState(read)

  useEffect(() => {
    const change = () => setPath(read())
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])

  const [page, id] = path.split('/')
  const open = (runId) => { window.location.hash = `#/run/${runId}` }

  return (
    <>
      <header className="top">
        <a className="brand" href="#/">Ferry</a>
        <nav aria-label="Main">
          <a href="#/" aria-current={page === '' ? 'page' : undefined}>New run</a>
          <a href="#/history" aria-current={page === 'history' ? 'page' : undefined}>Run history</a>
        </nav>
      </header>
      {page === 'run' && id ? <Run key={id} id={id} />
        : page === 'history' ? <main><History open={open} /></main>
          : <main><Start open={open} /></main>}
    </>
  )
}
