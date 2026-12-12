export type RunStateName = 'Running' | 'Complete' | 'Stopped' | 'Failed'
export type JobStatus = 'Ready' | 'Queued' | 'Running' | 'Complete' | 'Failed' | 'Stopped'

export interface JobRecord {
  start: number
  end?: number
  code?: number
  done?: number
  total?: number
  unit?: string
}

export interface PipelineRun {
  start: number
  end?: number
  state: RunStateName
  stage: string
  selected: string[]
  jobs: Record<string, JobRecord>
  messages: string[]
  log?: string
  stamp?: string
  folder?: string
  stopping?: boolean
}

export interface SourceEstimate {
  seconds?: number
  last?: number
}

export interface DashboardSnapshot {
  run: PipelineRun | null
  history: PipelineRun[]
  sources: Record<string, SourceEstimate>
  today: string
  since: string
  now: number
}

export interface DescribedJob {
  key: string
  name: string
  initials: string
  language: 'Marathi' | 'English' | 'Mixed'
  status: JobStatus
  elapsed: number | null
  progress: number
  label: string
  hint: string
  eta: string
  estimateSeconds?: number
}
