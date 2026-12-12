import { FolderOpen } from 'lucide-react'
import { formatDuration } from '../lib/scrapers'
import type { PipelineRun } from '../types'
import { StatusBadge } from './StatusBadge'

interface RunHistoryProps {
  history: PipelineRun[]
  onOpenResults: (stamp: string) => void
}

export function RunHistory({ history, onOpenResults }: RunHistoryProps) {
  return (
    <section aria-label="Run history" className="space-y-6">
      <div className="flex flex-col gap-1 border-b pb-5" style={{ borderColor: 'var(--border)' }}>
        <span
          className="font-mono-tabular text-[11px] uppercase tracking-[0.14em]"
          style={{ color: 'var(--muted)' }}
        >
          Archive Ledger
        </span>
        <h1 className="font-display text-3xl font-semibold tracking-tight sm:text-4xl">
          Run History
        </h1>
        <p className="text-sm" style={{ color: 'var(--muted)' }}>
          Recent dashboard sweeps and offline corpus builds recorded on this computer.
        </p>
      </div>

      <div
        className="border"
        style={{
          borderColor: 'var(--border)',
          backgroundColor: 'var(--surface)',
        }}
      >
        {history.length === 0 ? (
          <p className="px-6 py-14 text-center text-sm" style={{ color: 'var(--muted)' }}>
            Your completed, stopped, and failed runs will appear here.
          </p>
        ) : (
          <div className="divide-y" style={{ borderColor: 'var(--border)' }}>
            {history.map((run) => {
              const duration = run.end ? formatDuration(run.end - run.start) : '—'
              const label = run.selected.length
                ? `${run.selected.length} scraper${run.selected.length === 1 ? '' : 's'}`
                : 'Offline rebuild'

              return (
                <div
                  key={`${run.start}-${run.stamp ?? 'run'}`}
                  className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6"
                  style={{ borderColor: 'var(--border)' }}
                >
                  <div>
                    <div className="font-semibold" style={{ color: 'var(--text)' }}>
                      {new Date(run.start * 1000).toLocaleString('en-GB')}
                    </div>
                    <div
                      className="font-mono-tabular mt-1 text-xs"
                      style={{ color: 'var(--muted)' }}
                    >
                      {label} · Duration {duration}
                      {run.stamp ? ` · #${run.stamp}` : ''}
                    </div>
                  </div>

                  <div className="flex items-center gap-3">
                    <StatusBadge status={run.state} />
                    {run.state === 'Complete' && run.stamp && (
                      <button
                        type="button"
                        onClick={() => onOpenResults(run.stamp!)}
                        className="inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-xs font-semibold transition-colors hover:bg-[var(--surface-subtle)]"
                        style={{
                          borderColor: 'var(--border-strong)',
                          backgroundColor: 'var(--surface-raised)',
                          color: 'var(--text)',
                        }}
                      >
                        <FolderOpen className="h-3.5 w-3.5" />
                        Open results
                      </button>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </section>
  )
}
