export const STEPS = [
  ['sources', 'Sources'],
  ['mapping', 'Mapping'],
  ['questions', 'Questions'],
  ['dry_run', 'Dry run'],
  ['load', 'Load'],
]

const STATUS = {
  running: ['info', 'Working'],
  waiting: ['warn', 'Needs you'],
  done: ['good', 'Loaded'],
  failed: ['bad', 'Failed'],
  interrupted: ['warn', 'Interrupted'],
  rejected: ['bad', 'Rejected'],
  stopped: ['bad', 'Stopped'],
  undone: ['plain', 'Undone'],
}

export const statusOf = (status) => STATUS[status] || ['plain', status]

export const stepName = (stage) => STEPS.find(([key]) => key === stage)?.[1] || stage

export const fieldName = (field) => (field ? field.replaceAll('_', ' ') : '')

export const when = (seconds) => new Date(seconds * 1000).toLocaleString()

export const costText = (usage) => (usage.price_set ? `$${usage.cost.toFixed(4)}` : 'No price set')
