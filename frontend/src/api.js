async function request(path, body) {
  let response
  try {
    response = await fetch(`/api${path}`, body === undefined ? undefined : {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  } catch {
    throw new Error('Cannot reach the Ferry server. Start it with "python -m ferry.api", then try again.')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) {
    const detail = typeof data?.detail === 'string' ? data.detail : null
    throw new Error(detail || 'The Ferry server could not do that. Check that it is running, then try again.')
  }
  return data
}

export const api = {
  sources: () => request('/sources'),
  runs: () => request('/runs'),
  run: (id) => request(`/runs/${id}`),
  trace: (id) => request(`/runs/${id}/trace`),
  start: (body) => request('/runs', body),
  mapping: (id, edits, values) => request(`/runs/${id}/mapping`, { edits, values }),
  answers: (id, answers) => request(`/runs/${id}/answers`, { answers }),
  readGaps: (id, csv) => request(`/runs/${id}/gaps/read`, { csv }),
  gapSheet: (id) => `/api/runs/${id}/gaps.csv`,
  correctionsSheet: (id) => `/api/runs/${id}/corrections.csv`,
  readCorrections: (id, csv) => request(`/runs/${id}/corrections/read`, { csv }),
  addCorrections: (id, csv) => request(`/runs/${id}/corrections`, { csv }),
  download: (id, kind) => `/api/runs/${id}/downloads/${kind}.csv`,
  decision: (id, action, planHash = '') => request(`/runs/${id}/decision`, { action, plan_hash: planHash }),
  resume: (id) => request(`/runs/${id}/resume`, { confirm: true }),
  undo: (id) => request(`/runs/${id}/undo`, { confirm: true }),
}
