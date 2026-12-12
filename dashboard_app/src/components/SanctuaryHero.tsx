import { lazy, Suspense } from 'react'
import { Play, RefreshCw, Square } from 'lucide-react'
import { formatDate } from '../lib/scrapers'
import { PeachBlossomMark } from './HankoCrest'

const BambooSanctuaryCanvas = lazy(() => import('./BambooSanctuaryCanvas'))

interface SanctuaryHeroProps {
  theme: 'light' | 'dark'
  since: string
  today: string
  busy: boolean
  stopping: boolean
  collecting: boolean
  selectedCount: number
  pending: boolean
  connected: boolean
  onStartOrStop: () => void
  onRebuildOffline: () => void
}

export function SanctuaryHero({
  theme,
  since,
  today,
  busy,
  stopping,
  collecting,
  selectedCount,
  pending,
  connected,
  onStartOrStop,
  onRebuildOffline,
}: SanctuaryHeroProps) {
  const startDisabled =
    !connected || pending || (busy ? !collecting || stopping : selectedCount === 0)
  const rebuildDisabled = !connected || busy || pending

  const primaryLabel = busy
    ? collecting
      ? stopping
        ? 'Stopping…'
        : 'Stop collection'
      : 'Processing…'
    : `Run selected (${selectedCount})`

  return (
    <section
      className="relative overflow-hidden border-x border-t px-6 py-8 sm:px-8 sm:py-10"
      style={{
        borderColor: 'var(--border)',
        backgroundColor: 'var(--surface)',
      }}
    >
      {/* Tier 3 lazy-loaded interactive sanctuary canvas with crisp reduced-motion fallback */}
      <Suspense fallback={null}>
        <BambooSanctuaryCanvas theme={theme} isRunning={busy} />
      </Suspense>

      {/* Soft readability scrim on left for guaranteed >= 4.5:1 text contrast */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-y-0 left-0 w-full md:w-3/4"
        style={{
          background:
            theme === 'dark'
              ? 'linear-gradient(90deg, var(--surface) 45%, transparent 100%)'
              : 'linear-gradient(90deg, var(--surface) 50%, transparent 100%)',
        }}
      />

      <div className="relative z-10 grid grid-cols-1 items-end gap-8 lg:grid-cols-12">
        <div className="lg:col-span-8">
          <div className="flex items-center gap-2">
            <PeachBlossomMark
              className="h-4 w-4 shrink-0"
              style={{ color: 'var(--secondary)' }}
            />
            <span
              className="font-mono-tabular text-xs font-medium uppercase tracking-[0.16em]"
              style={{ color: 'var(--secondary-ink)' }}
            >
              Nashik Kumbh Mela 2027 · Press Sanctuary
            </span>
          </div>

          <h1 className="font-display mt-3 text-4xl font-semibold tracking-tight sm:text-5xl">
            Scraper Operations
          </h1>

          <p className="mt-3 max-w-xl text-sm leading-relaxed sm:text-base" style={{ color: 'var(--muted)' }}>
            Collect Marathi &amp; English coverage across regional wires, track live crawl
            estimates, and assemble the offline translation &amp; Excel corpus.
          </p>

          <div
            className="font-mono-tabular mt-4 inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs"
            style={{
              borderColor: 'var(--border)',
              backgroundColor: 'var(--surface-subtle)',
              color: 'var(--text-secondary)',
            }}
          >
            <span>Window</span>
            <span style={{ color: 'var(--primary)' }}>
              {since ? `${formatDate(since)} – ${formatDate(today)}` : 'Loading window…'}
            </span>
          </div>
        </div>

        {/* Right 4 cols: Primary & Secondary Actions */}
        <div className="flex flex-wrap items-center gap-3 lg:col-span-4 lg:justify-end">
          <button
            type="button"
            onClick={onRebuildOffline}
            disabled={rebuildDisabled}
            className="inline-flex h-11 items-center gap-2 rounded-md border px-4 text-sm font-semibold transition-colors hover:bg-[var(--surface-subtle)] disabled:cursor-not-allowed disabled:opacity-45"
            style={{
              borderColor: 'var(--border-strong)',
              backgroundColor: 'var(--surface-raised)',
              color: 'var(--text)',
            }}
          >
            <RefreshCw className="h-4 w-4" strokeWidth={1.75} />
            Rebuild offline
          </button>

          <button
            type="button"
            onClick={onStartOrStop}
            disabled={startDisabled}
            className="inline-flex h-11 items-center gap-2 rounded-md px-5 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-45"
            style={{
              backgroundColor:
                busy && collecting ? 'var(--danger)' : 'var(--primary)',
              color:
                busy && collecting ? '#ffffff' : 'var(--primary-fg)',
            }}
          >
            {busy && collecting ? (
              <Square className="h-4 w-4 fill-current" />
            ) : (
              <Play className="h-4 w-4 fill-current" />
            )}
            <span>{primaryLabel}</span>
          </button>
        </div>
      </div>
    </section>
  )
}
