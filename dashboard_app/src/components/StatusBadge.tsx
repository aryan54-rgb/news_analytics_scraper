import type { JobStatus, RunStateName } from '../types'

type BadgeVariant = JobStatus | RunStateName

const STYLES: Record<BadgeVariant, { bg: string; fg: string; dot: string; pulse?: boolean }> = {
  Ready: {
    bg: 'var(--surface-subtle)',
    fg: 'var(--muted)',
    dot: 'var(--muted)',
  },
  Queued: {
    bg: 'var(--accent-soft)',
    fg: 'var(--accent-ink)',
    dot: 'var(--accent)',
  },
  Running: {
    bg: 'var(--running-soft)',
    fg: 'var(--running)',
    dot: 'var(--running)',
    pulse: true,
  },
  Complete: {
    bg: 'var(--success-soft)',
    fg: 'var(--primary-ink)',
    dot: 'var(--success)',
  },
  Failed: {
    bg: 'var(--danger-soft)',
    fg: 'var(--danger)',
    dot: 'var(--danger)',
  },
  Stopped: {
    bg: 'var(--secondary-soft)',
    fg: 'var(--secondary-ink)',
    dot: 'var(--secondary)',
  },
}

export function StatusBadge({ status }: { status: BadgeVariant }) {
  const style = STYLES[status] ?? STYLES.Ready

  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold tracking-wide whitespace-nowrap"
      style={{ backgroundColor: style.bg, color: style.fg }}
    >
      <span className="relative flex h-1.5 w-1.5">
        {style.pulse && (
          <span
            className="absolute inline-flex h-full w-full animate-ping rounded-full opacity-75"
            style={{ backgroundColor: style.dot }}
          />
        )}
        <span
          className="relative inline-flex h-1.5 w-1.5 rounded-full"
          style={{ backgroundColor: style.dot }}
        />
      </span>
      {status}
    </span>
  )
}
