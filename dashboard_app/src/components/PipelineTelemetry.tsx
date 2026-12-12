import { Terminal } from 'lucide-react'
import { motion } from 'motion/react'
import { formatDuration, getPublisherName } from '../lib/scrapers'
import type { DashboardSnapshot, DescribedJob, JobStatus } from '../types'

interface PipelineTelemetryProps {
  snapshot: DashboardSnapshot
  selected: Set<string>
  jobsMap: Record<string, DescribedJob>
  onOpenPipelineLog: () => void
}

const SEGMENT_COLORS: Record<JobStatus, string> = {
  Ready: 'var(--border)',
  Queued: 'var(--accent)',
  Running: 'var(--running)',
  Complete: 'var(--success)',
  Failed: 'var(--danger)',
  Stopped: 'var(--secondary)',
}

export function PipelineTelemetry({
  snapshot,
  selected,
  jobsMap,
  onOpenPipelineLog,
}: PipelineTelemetryProps) {
  const run = snapshot.run
  const busy = run?.state === 'Running'
  const group = run ? run.selected : [...selected]
  const statuses = group.map((k) => jobsMap[k]?.status ?? 'Ready')

  const countBy = (target: JobStatus) => statuses.filter((s) => s === target).length
  const runningCount = countBy('Running')
  const completeCount = countBy('Complete')
  const failedCount = countBy('Failed')

  const stageLabel = !run
    ? 'Ready to collect'
    : busy
      ? run.stopping
        ? 'Stopping collection…'
        : run.stage
      : `Pipeline ${run.state.toLowerCase()}`

  const countLabel = run
    ? group.length
      ? `${completeCount} of ${group.length} scraper${group.length === 1 ? '' : 's'} complete`
      : 'Offline rebuild'
    : `${selected.size} scraper${selected.size === 1 ? '' : 's'} selected`

  const elapsedLabel = run
    ? `Elapsed ${formatDuration((run.end ?? snapshot.now) - run.start)}`
    : 'Waiting to start'

  return (
    <section
      aria-label="Pipeline telemetry"
      className="grid grid-cols-1 border-y lg:grid-cols-12"
      style={{
        borderColor: 'var(--border)',
        backgroundColor: 'var(--surface)',
      }}
    >
      {/* Left 7 columns: Stage, segmented progress bar, and timestamps */}
      <div className="flex flex-col justify-between gap-4 p-5 sm:p-6 lg:col-span-7">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <span
              className="font-mono-tabular block text-[11px] uppercase tracking-[0.14em]"
              style={{ color: 'var(--muted)' }}
            >
              01 / Pipeline Stage
            </span>
            <h2 className="font-display mt-1 text-xl font-semibold tracking-tight sm:text-2xl">
              {stageLabel}
            </h2>
          </div>

          <button
            type="button"
            onClick={onOpenPipelineLog}
            disabled={!run}
            className="inline-flex h-9 items-center gap-2 rounded-md border px-3 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-45"
            style={{
              borderColor: 'var(--border-strong)',
              backgroundColor: 'var(--surface-raised)',
              color: 'var(--text)',
            }}
          >
            <Terminal className="h-3.5 w-3.5" strokeWidth={1.75} />
            Pipeline log
          </button>
        </div>

        {/* Segmented Swiss & Bamboo progress strip */}
        <div className="flex gap-1 py-1" role="group" aria-label="Per-publisher run status">
          {group.length > 0 ? (
            group.map((key, idx) => {
              const status = statuses[idx]
              const isSegRunning = status === 'Running'
              const isSegQueued = status === 'Queued'
              return (
                <motion.span
                  key={key}
                  layout
                  initial={false}
                  animate={{
                    scaleY: isSegRunning ? 1.15 : 1,
                    opacity: status === 'Ready' ? 0.65 : 1,
                  }}
                  transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
                  title={`${getPublisherName(key)} · ${status}`}
                  className={`relative h-2.5 flex-1 overflow-hidden rounded-xs ${
                    isSegRunning ? 'progress-flow-running' : ''
                  }`}
                  style={
                    isSegRunning
                      ? undefined
                      : { backgroundColor: SEGMENT_COLORS[status] }
                  }
                >
                  {isSegQueued && (
                    <span className="progress-flow-queued absolute inset-0 block h-full w-full" />
                  )}
                </motion.span>
              )
            })
          ) : (
            <span
              className="h-2.5 flex-1 rounded-xs"
              style={{ backgroundColor: 'var(--border)' }}
            />
          )}
        </div>

        <div
          className="font-mono-tabular flex flex-wrap items-center justify-between gap-2 text-xs"
          style={{ color: 'var(--muted)' }}
        >
          <span>{countLabel}</span>
          <span>{elapsedLabel}</span>
        </div>
      </div>

      {/* Right 5 columns: Swiss hairline tabular KPI grid */}
      <div
        className="grid grid-cols-3 border-t lg:col-span-5 lg:border-t-0 lg:border-l"
        style={{ borderColor: 'var(--border)' }}
      >
        <MetricCell
          index="02"
          label="Running"
          value={runningCount}
          accent="var(--running)"
        />
        <MetricCell
          index="03"
          label="Completed"
          value={completeCount}
          accent="var(--primary)"
          bordered
        />
        <MetricCell
          index="04"
          label="Failed"
          value={failedCount}
          accent="var(--danger)"
          bordered
        />
      </div>
    </section>
  )
}

function MetricCell({
  index,
  label,
  value,
  accent,
  bordered = false,
}: {
  index: string
  label: string
  value: number
  accent: string
  bordered?: boolean
}) {
  return (
    <div
      className={`flex flex-col justify-between p-5 sm:p-6 ${bordered ? 'border-l' : ''}`}
      style={{ borderColor: 'var(--border)' }}
    >
      <div className="flex items-center justify-between">
        <span
          className="font-mono-tabular text-[11px] uppercase tracking-[0.12em]"
          style={{ color: 'var(--muted)' }}
        >
          {index}
        </span>
        <span
          className="h-1.5 w-4 rounded-full"
          style={{ backgroundColor: value > 0 ? accent : 'var(--border)' }}
        />
      </div>
      <div className="mt-4">
        <strong
          className="font-mono-tabular block text-3xl font-semibold tracking-tight sm:text-4xl"
          style={{ color: value > 0 ? accent : 'var(--text)' }}
        >
          {value}
        </strong>
        <span className="mt-1 block text-xs font-medium" style={{ color: 'var(--muted)' }}>
          {label}
        </span>
      </div>
    </div>
  )
}
