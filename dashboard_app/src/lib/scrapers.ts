import type { DashboardSnapshot, DescribedJob, JobStatus } from '../types'

export const PUBLISHER_META: Record<
  string,
  { name: string; language: 'Marathi' | 'English' | 'Mixed'; region: string }
> = {
  esakal: { name: 'eSakal', language: 'Marathi', region: 'Maharashtra' },
  pudhari: { name: 'Pudhari', language: 'Marathi', region: 'Kolhapur & Nashik' },
  saamtv: { name: 'Saam TV', language: 'Marathi', region: 'Maharashtra' },
  sarkarnama: { name: 'Sarkarnama', language: 'Marathi', region: 'Political Desk' },
  mt: { name: 'Maharashtra Times', language: 'Marathi', region: 'Maharashtra' },
  mt_archive: { name: 'MT Archive', language: 'Marathi', region: 'Historical' },
  news18marathi: { name: 'News18 Marathi', language: 'Marathi', region: 'Maharashtra' },
  news18: { name: 'News18', language: 'English', region: 'National' },
  lokmattimes: { name: 'Lokmat Times', language: 'English', region: 'Maharashtra' },
  abpmajha: { name: 'ABP Majha', language: 'Marathi', region: 'Maharashtra' },
  hindustantimes: { name: 'Hindustan Times', language: 'English', region: 'National' },
  tv9marathi: { name: 'TV9 Marathi', language: 'Marathi', region: 'Maharashtra' },
  timesofindia: { name: 'Times of India', language: 'English', region: 'National' },
  indianexpress: { name: 'Indian Express', language: 'English', region: 'National' },
  lokmat: { name: 'Lokmat', language: 'Marathi', region: 'Maharashtra' },
  gnews: { name: 'Google News', language: 'Mixed', region: 'Aggregator' },
  web: { name: 'Web & Blogs', language: 'Mixed', region: 'Open web' },
  deshdoot: { name: 'Deshdoot', language: 'Marathi', region: 'Nashik Local' },
  punekarnews: { name: 'Punekar News', language: 'English', region: 'Pune & Nashik' },
  punemirror: { name: 'Pune Mirror', language: 'English', region: 'Pune & Nashik' },
  urbanacres: { name: 'Urban Acres', language: 'English', region: 'Real estate & infra' },
  epunyanagari: { name: 'Punya Nagari', language: 'Marathi', region: 'Pune & Nashik' },
  loksatta: { name: 'Loksatta', language: 'Marathi', region: 'Maharashtra' },
  saamana: { name: 'Saamana', language: 'Marathi', region: 'Maharashtra' },
  mahaenews: { name: 'Maha E News', language: 'Marathi', region: 'Maharashtra' },
  dainikprabhat: { name: 'Dainik Prabhat', language: 'Marathi', region: 'Pune & Nashik' },
  mymahanagar: { name: 'My Mahanagar', language: 'Marathi', region: 'Maharashtra' },
  navarashtra: { name: 'Navarashtra', language: 'Marathi', region: 'Maharashtra' },
}

export function getPublisherName(key: string): string {
  if (PUBLISHER_META[key]) return PUBLISHER_META[key].name
  if (key.startsWith('gnews_')) {
    return key
      .slice(6)
      .split(/[_-]+/)
      .filter(Boolean)
      .map((part) => part[0].toUpperCase() + part.slice(1))
      .join(' ')
  }
  if (key.startsWith('web_')) {
    return key.slice(4)
  }
  return key
}

export function getPublisherLanguage(key: string): 'Marathi' | 'English' | 'Mixed' {
  if (PUBLISHER_META[key]) return PUBLISHER_META[key].language
  if (key.startsWith('gnews_') || key.startsWith('web_')) return 'Mixed'
  return 'Mixed'
}

export function getPublisherInitials(name: string): string {
  return name
    .split(/\s+/)
    .map((w) => w[0] ?? '')
    .join('')
    .slice(0, 2)
    .toUpperCase()
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return '—'
  if (seconds >= 3600) {
    return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
  }
  if (seconds >= 60) {
    return `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`
  }
  return `${Math.max(0, Math.floor(seconds))}s`
}

export function formatDate(value: string | number): string {
  return new Date(value).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}

export function describeJob(key: string, state: DashboardSnapshot): DescribedJob {
  const run = state.run
  const row = run?.jobs?.[key]
  const active = run?.selected?.includes(key) ?? false
  const sourceMeta = state.sources[key] ?? {}
  const estimate = sourceMeta.seconds
  const meta = PUBLISHER_META[key] ?? {
    name: key,
    language: 'Mixed' as const,
    region: 'Wire',
  }

  let status: JobStatus = 'Ready'
  if (active) {
    if (row?.code === 0) status = 'Complete'
    else if (run?.stopping) status = 'Stopped'
    else if (row?.end) status = 'Failed'
    else if (run?.state !== 'Running') status = 'Stopped'
    else if (row) status = 'Running'
    else status = 'Queued'
  }

  const elapsed = row ? (row.end ?? run?.end ?? state.now) - row.start : null
  let remaining: number | null | undefined = estimate
  let progress = 0
  let label = '0%'
  let hint =
    estimate && sourceMeta.last
      ? `Based on successful runs. Last completed ${formatDate(sourceMeta.last * 1000)}`
      : 'No previous completion'

  if (status === 'Running' && row) {
    if (row.total && row.done != null) {
      progress = Math.min(1, row.done / row.total)
      label = `${Math.floor(progress * 100)}%`
      hint = `${row.done} of ${row.total} ${row.unit ?? 'items'} scanned`
      if (row.done >= 2 && elapsed != null && progress > 0) {
        remaining = (elapsed * (1 - progress)) / progress
      } else if (estimate && elapsed != null) {
        remaining = estimate - elapsed
      }
    } else if (estimate && elapsed != null) {
      progress = Math.min(0.99, elapsed / estimate)
      label = `~${Math.floor(progress * 100)}%`
      remaining = estimate - elapsed
    } else {
      label = '…'
    }
  } else if (status === 'Complete') {
    progress = 1
    label = '100%'
    remaining = null
  } else if (status === 'Failed' || status === 'Stopped') {
    label = '—'
    remaining = null
  }

  const eta =
    remaining == null
      ? status === 'Running'
        ? 'Learning…'
        : '—'
      : remaining <= 0
        ? 'Over estimate'
        : `~${formatDuration(Math.ceil(remaining))}`

  return {
    key,
    name: meta.name,
    initials: getPublisherInitials(meta.name),
    language: meta.language,
    status,
    elapsed,
    progress,
    label,
    hint,
    eta,
    estimateSeconds: estimate,
  }
}
