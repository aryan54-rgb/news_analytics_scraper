import { useMemo, useState } from 'react'
import { Search, Terminal } from 'lucide-react'
import { motion } from 'motion/react'
import { formatDuration } from '../lib/scrapers'
import type { DescribedJob, JobStatus } from '../types'
import { StatusBadge } from './StatusBadge'

function ProgressBar({
  progress,
  status,
}: {
  progress: number
  status: JobStatus
}) {
  const pct = Math.max(0, Math.min(100, Math.round(progress * 100)))
  const isRunning = status === 'Running'
  const isQueued = status === 'Queued'
  const isComplete = status === 'Complete'
  const isFailed = status === 'Failed'
  const isStopped = status === 'Stopped'

  const fillClass = isRunning
    ? 'progress-flow-running'
    : isComplete
      ? 'progress-flow-complete'
      : ''

  const solidColor = isFailed
    ? 'var(--danger)'
    : isStopped
      ? 'var(--secondary)'
      : 'var(--primary)'

  return (
    <div
      className="relative h-2 flex-1 overflow-hidden rounded-full border"
      style={{
        backgroundColor: 'var(--surface-subtle)',
        borderColor: 'var(--border)',
      }}
    >
      {isQueued && pct === 0 ? (
        <div className="progress-flow-queued absolute inset-y-0 left-0 w-2/3 rounded-full" />
      ) : (
        <motion.div
          initial={false}
          animate={{ width: `${pct}%` }}
          transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
          className={`relative h-full rounded-full ${fillClass}`}
          style={fillClass ? undefined : { backgroundColor: solidColor }}
        >
          {isRunning && pct > 2 && (
            <span className="progress-lantern-tip absolute top-0 right-0 h-full w-1.5 rounded-full" />
          )}
        </motion.div>
      )}
      {/* Subtle bamboo-joint tick hairlines */}
      <div
        aria-hidden="true"
        className="bamboo-track-ticks pointer-events-none absolute inset-0"
      />
    </div>
  )
}

interface ScraperTableProps {
  jobs: DescribedJob[]
  selected: Set<string>
  busy: boolean
  activeJobKeys: Set<string>
  onToggleOne: (key: string, checked: boolean) => void
  onToggleAllVisible: (visibleKeys: string[], checked: boolean) => void
  onOpenLog: (key: string) => void
}

const AVATAR_SWATCHES = [
  { bg: 'var(--primary-soft)', fg: 'var(--primary-ink)' },
  { bg: 'var(--secondary-soft)', fg: 'var(--secondary-ink)' },
  { bg: 'var(--accent-soft)', fg: 'var(--accent-ink)' },
  { bg: 'var(--running-soft)', fg: 'var(--running)' },
]

const STATUS_OPTIONS: Array<'All statuses' | JobStatus> = [
  'All statuses',
  'Ready',
  'Queued',
  'Running',
  'Complete',
  'Failed',
  'Stopped',
]

export function ScraperTable({
  jobs,
  selected,
  busy,
  activeJobKeys,
  onToggleOne,
  onToggleAllVisible,
  onOpenLog,
}: ScraperTableProps) {
  const [query, setQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<'All statuses' | JobStatus>('All statuses')
  const [langFilter, setLangFilter] = useState<'All' | 'Marathi' | 'English'>('All')

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    return jobs.filter((job) => {
      const matchesQuery =
        !q ||
        job.name.toLowerCase().includes(q) ||
        job.key.toLowerCase().includes(q) ||
        job.language.toLowerCase().includes(q)
      const matchesStatus = statusFilter === 'All statuses' || job.status === statusFilter
      const matchesLang = langFilter === 'All' || job.language === langFilter
      return matchesQuery && matchesStatus && matchesLang
    })
  }, [jobs, query, statusFilter, langFilter])

  const visibleKeys = visible.map((j) => j.key)
  const allChecked = visible.length > 0 && visible.every((j) => selected.has(j.key))
  const someChecked = !allChecked && visible.some((j) => selected.has(j.key))

  return (
    <section
      aria-label="Publisher scrapers"
      className="border"
      style={{
        borderColor: 'var(--border)',
        backgroundColor: 'var(--surface)',
      }}
    >
      {/* Toolbar */}
      <div
        className="flex flex-col gap-4 border-b px-5 py-4 lg:flex-row lg:items-center lg:justify-between lg:px-6"
        style={{ borderColor: 'var(--border)' }}
      >
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="font-display text-lg font-semibold tracking-tight sm:text-xl">
            Publisher Wire
          </h2>
          <span
            className="font-mono-tabular rounded-full px-2.5 py-0.5 text-xs font-semibold"
            style={{
              backgroundColor: 'var(--primary-soft)',
              color: 'var(--primary-ink)',
            }}
          >
            {visible.length} / {jobs.length}
          </span>

          {/* Language quick pills */}
          <div
            className="ml-0 flex items-center gap-1 rounded-md border p-0.5 sm:ml-2"
            style={{
              borderColor: 'var(--border)',
              backgroundColor: 'var(--surface-subtle)',
            }}
            role="group"
            aria-label="Filter by language"
          >
            {(['All', 'Marathi', 'English'] as const).map((lang) => {
              const active = langFilter === lang
              return (
                <button
                  key={lang}
                  type="button"
                  onClick={() => setLangFilter(lang)}
                  className="rounded px-2.5 py-1 text-xs font-medium transition-colors"
                  style={{
                    backgroundColor: active ? 'var(--surface-raised)' : 'transparent',
                    color: active ? 'var(--text)' : 'var(--muted)',
                    boxShadow: active ? 'var(--shadow-hairline)' : 'none',
                  }}
                >
                  {lang}
                </button>
              )
            })}
          </div>
        </div>

        {/* Search & status filter */}
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <label
            className="flex h-9 items-center gap-2 rounded-md border px-3 text-sm transition-colors focus-within:ring-2 focus-within:ring-[var(--primary)]"
            style={{
              borderColor: 'var(--border-strong)',
              backgroundColor: 'var(--surface-raised)',
            }}
          >
            <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--muted)' }} />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search publishers…"
              aria-label="Search scrapers"
              className="w-full bg-transparent text-sm outline-none sm:w-48 lg:w-64"
              style={{ color: 'var(--text)' }}
            />
          </label>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as 'All statuses' | JobStatus)}
            aria-label="Filter by status"
            className="h-9 rounded-md border px-3 text-sm font-medium"
            style={{
              borderColor: 'var(--border-strong)',
              backgroundColor: 'var(--surface-raised)',
              color: 'var(--text)',
            }}
          >
            {STATUS_OPTIONS.map((opt) => (
              <option key={opt} value={opt}>
                {opt}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Desktop Swiss Hairline Table */}
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full border-collapse text-left text-sm tabular-nums">
          <thead>
            <tr
              className="border-b text-xs uppercase tracking-[0.08em]"
              style={{
                borderColor: 'var(--border)',
                backgroundColor: 'var(--surface-subtle)',
                color: 'var(--muted)',
              }}
            >
              <th className="w-12 py-3 pl-6 pr-2">
                <input
                  type="checkbox"
                  aria-label="Select visible scrapers"
                  checked={allChecked}
                  ref={(el) => {
                    if (el) el.indeterminate = someChecked
                  }}
                  disabled={busy || visible.length === 0}
                  onChange={(e) => onToggleAllVisible(visibleKeys, e.target.checked)}
                  className="h-4 w-4 cursor-pointer accent-[var(--primary)] disabled:cursor-not-allowed"
                />
              </th>
              <th className="py-3 px-3 font-semibold">Publisher</th>
              <th className="py-3 px-3 font-semibold">Status</th>
              <th className="w-56 py-3 px-3 font-semibold lg:w-72">Progress</th>
              <th className="py-3 px-3 font-semibold">Elapsed</th>
              <th className="py-3 px-3 font-semibold">
                {busy ? 'Est. remaining' : 'Est. duration'}
              </th>
              <th className="py-3 pl-3 pr-6 text-right font-semibold">Log</th>
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-12 text-center text-sm" style={{ color: 'var(--muted)' }}>
                  No publishers match these filters.
                </td>
              </tr>
            ) : (
              visible.map((job, idx) => {
                const swatch = AVATAR_SWATCHES[idx % AVATAR_SWATCHES.length]
                const hasLog = activeJobKeys.has(job.key)
                const isSelected = selected.has(job.key)

                return (
                  <tr
                    key={job.key}
                    className="border-b transition-colors hover:bg-[var(--surface-subtle)]"
                    style={{ borderColor: 'var(--border)' }}
                  >
                    <td className="py-3.5 pl-6 pr-2">
                      <input
                        id={`cb-${job.key}`}
                        type="checkbox"
                        checked={isSelected}
                        disabled={busy}
                        aria-label={job.name}
                        onChange={(e) => onToggleOne(job.key, e.target.checked)}
                        className="h-4 w-4 cursor-pointer accent-[var(--primary)] disabled:cursor-not-allowed"
                      />
                    </td>
                    <td className="py-3.5 px-3">
                      <label
                        htmlFor={`cb-${job.key}`}
                        className="flex cursor-pointer items-center gap-3"
                      >
                        <span
                          className="font-mono-tabular grid h-8 w-8 shrink-0 place-items-center rounded-md text-xs font-bold"
                          style={{ backgroundColor: swatch.bg, color: swatch.fg }}
                        >
                          {job.initials}
                        </span>
                        <div>
                          <span className="block font-semibold" style={{ color: 'var(--text)' }}>
                            {job.name}
                          </span>
                          <span
                            className="font-mono-tabular block text-[11px]"
                            style={{ color: 'var(--muted)' }}
                          >
                            {job.language} · {job.key}
                          </span>
                        </div>
                      </label>
                    </td>
                    <td className="py-3.5 px-3">
                      <StatusBadge status={job.status} />
                    </td>
                    <td className="py-3.5 px-3" title={job.hint}>
                      <div className="flex items-center gap-3">
                        <ProgressBar progress={job.progress} status={job.status} />
                        <span
                          className="font-mono-tabular w-11 text-right text-xs"
                          style={{ color: 'var(--muted)' }}
                        >
                          {job.label}
                        </span>
                      </div>
                    </td>
                    <td
                      className="font-mono-tabular py-3.5 px-3 text-xs"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      {formatDuration(job.elapsed)}
                    </td>
                    <td
                      className="font-mono-tabular py-3.5 px-3 text-xs"
                      title={job.hint}
                      style={{ color: 'var(--muted)' }}
                    >
                      {job.eta}
                    </td>
                    <td className="py-3.5 pl-3 pr-6 text-right">
                      <button
                        type="button"
                        onClick={() => onOpenLog(job.key)}
                        disabled={!hasLog}
                        aria-label={`${job.name} log`}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-md border transition-colors hover:bg-[var(--surface-raised)] disabled:cursor-not-allowed disabled:opacity-35"
                        style={{
                          borderColor: hasLog ? 'var(--border-strong)' : 'transparent',
                          color: 'var(--text-secondary)',
                        }}
                      >
                        <Terminal className="h-3.5 w-3.5" strokeWidth={1.75} />
                      </button>
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Mobile Responsive Card List (< 768px) */}
      <div className="divide-y md:hidden" style={{ borderColor: 'var(--border)' }}>
        <div
          className="flex items-center justify-between px-4 py-2.5 text-xs font-semibold"
          style={{
            backgroundColor: 'var(--surface-subtle)',
            color: 'var(--muted)',
          }}
        >
          <label className="flex items-center gap-2.5">
            <input
              type="checkbox"
              checked={allChecked}
              ref={(el) => {
                if (el) el.indeterminate = someChecked
              }}
              disabled={busy || visible.length === 0}
              onChange={(e) => onToggleAllVisible(visibleKeys, e.target.checked)}
              className="h-4 w-4 accent-[var(--primary)]"
            />
            Select visible scrapers
          </label>
          <span className="font-mono-tabular">{selected.size} selected</span>
        </div>

        {visible.length === 0 ? (
          <p className="px-4 py-10 text-center text-sm" style={{ color: 'var(--muted)' }}>
            No publishers match these filters.
          </p>
        ) : (
          visible.map((job, idx) => {
            const swatch = AVATAR_SWATCHES[idx % AVATAR_SWATCHES.length]
            const hasLog = activeJobKeys.has(job.key)
            return (
              <div
                key={job.key}
                className="flex flex-col gap-3 px-4 py-3.5"
                style={{ borderColor: 'var(--border)' }}
              >
                <div className="flex items-center justify-between gap-2">
                  <label className="flex min-w-0 items-center gap-2.5">
                    <input
                      type="checkbox"
                      checked={selected.has(job.key)}
                      disabled={busy}
                      onChange={(e) => onToggleOne(job.key, e.target.checked)}
                      className="h-4 w-4 shrink-0 accent-[var(--primary)]"
                    />
                    <span
                      className="font-mono-tabular grid h-7 w-7 shrink-0 place-items-center rounded text-[11px] font-bold"
                      style={{ backgroundColor: swatch.bg, color: swatch.fg }}
                    >
                      {job.initials}
                    </span>
                    <span className="truncate font-semibold">{job.name}</span>
                  </label>

                  <div className="flex items-center gap-2">
                    <StatusBadge status={job.status} />
                    <button
                      type="button"
                      onClick={() => onOpenLog(job.key)}
                      disabled={!hasLog}
                      aria-label={`${job.name} log`}
                      className="inline-flex h-8 w-8 items-center justify-center rounded border disabled:opacity-35"
                      style={{ borderColor: 'var(--border-strong)' }}
                    >
                      <Terminal className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                <div className="flex items-center gap-2.5 pl-6">
                  <ProgressBar progress={job.progress} status={job.status} />
                  <span
                    className="font-mono-tabular text-xs"
                    style={{ color: 'var(--muted)' }}
                  >
                    {job.label}
                  </span>
                </div>

                <div
                  className="font-mono-tabular flex justify-between pl-6 text-xs"
                  style={{ color: 'var(--muted)' }}
                >
                  <span>Elapsed: {formatDuration(job.elapsed)}</span>
                  <span>Est: {job.eta}</span>
                </div>
              </div>
            )
          })
        )}
      </div>

      {/* Footer footnote */}
      <p
        className="border-t px-5 py-3.5 text-xs leading-relaxed sm:px-6"
        style={{
          borderColor: 'var(--border)',
          color: 'var(--muted)',
          backgroundColor: 'var(--surface-subtle)',
        }}
      >
        Estimates use recent successful runs or live scan speed. A tilde (~) marks estimated
        progress. Times exclude the export steps.
      </p>
    </section>
  )
}
