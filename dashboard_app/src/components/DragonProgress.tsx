import { getPublisherName } from '../lib/scrapers'
import type { JobStatus } from '../types'
import './dragon-progress.css'

const PELLET_COLORS: Record<JobStatus, string> = {
  Ready: 'var(--border-strong)',
  Queued: 'var(--accent)',
  Running: 'var(--running)',
  Complete: 'var(--success)',
  Failed: 'var(--danger)',
  Stopped: 'var(--secondary)',
}

export function DragonProgress({
  publishers,
  statuses,
  complete,
  running,
}: {
  publishers: string[]
  statuses: JobStatus[]
  complete: number
  running: boolean
}) {
  const total = publishers.length
  const progress = `${(100 * complete) / total}%`
  const remaining = publishers
    .map((key, index) => ({ key, status: statuses[index] }))
    .filter(({ status }) => status !== 'Complete')

  return (
    <div className="dragon-progress">
      <div
        className="sr-only"
        role="progressbar"
        aria-label="Scrapers completed"
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={complete}
        aria-valuetext={`${complete} of ${total} scrapers complete`}
      />
      <div className="dragon-progress-lane" aria-hidden="true">
        <div className="dragon-progress-rail" />
        {publishers.map((key, index) => {
          const pellet = remaining[index - complete]
          return (
            <span
              key={key}
              className={pellet ? 'dragon-pellet' : 'dragon-pellet dragon-pellet-eaten'}
              title={pellet ? `${getPublisherName(pellet.key)} · ${pellet.status}` : undefined}
              style={{
                left: `${(100 * (index + 1)) / total}%`,
                backgroundColor: pellet ? PELLET_COLORS[pellet.status] : 'var(--dragon-gold)',
              }}
            />
          )
        })}
        <div className="dragon-progress-body" style={{ width: progress }}>
          <span className="dragon-tail" />
          <span className="dragon-ribbon" />
        </div>
        <div className="dragon-position" style={{ left: progress }}>
          <div className="dragon-head">
            <span className="dragon-horn dragon-horn-far" />
            <span className="dragon-horn dragon-horn-near" />
            <span className="dragon-mane" />
            <span className="dragon-face" />
            <span className="dragon-mouth" />
            <span
              key={complete}
              className={running && complete > 0 ? 'dragon-jaw dragon-chomp' : 'dragon-jaw'}
            />
            <span className="dragon-snout" />
            <span className="dragon-eye" />
            <span className="dragon-nostril" />
          </div>
        </div>
      </div>
    </div>
  )
}
