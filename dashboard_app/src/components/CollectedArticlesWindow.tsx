import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ExternalLink,
  Layers,
  Moon,
  RefreshCw,
  Search,
  Sun,
} from 'lucide-react'
import { getPublisherInitials, getPublisherLanguage, getPublisherName } from '../lib/scrapers'
import type { ArticleCountsResponse, PublisherChannel } from '../types'
import { HankoCrest, PeachBlossomMark } from './HankoCrest'
import { StatusBadge } from './StatusBadge'

interface CollectedArticlesViewProps {
  onOpenNewWindow?: () => void
  onConnectionChange?: (connected: boolean) => void
}

interface CollectedArticlesWindowProps {
  theme: 'light' | 'dark'
  onToggleTheme: () => void
}

type SortField = 'total' | 'added' | 'name' | 'language'
type SortDir = 'asc' | 'desc'
type ChannelFilter = 'all' | PublisherChannel
type LanguageFilter = 'All' | 'Marathi' | 'English' | 'Mixed'

interface TableRow {
  source: string
  name: string
  initials: string
  language: 'Marathi' | 'English' | 'Mixed'
  channel: PublisherChannel
  total: number
  added: number | null
  subCount?: number
}

const AVATAR_SWATCHES = [
  { bg: 'var(--primary-soft)', fg: 'var(--primary-ink)' },
  { bg: 'var(--secondary-soft)', fg: 'var(--secondary-ink)' },
  { bg: 'var(--accent-soft)', fg: 'var(--accent-ink)' },
  { bg: 'var(--running-soft)', fg: 'var(--running)' },
]

const CHANNEL_LABELS: Record<PublisherChannel, string> = {
  primary: 'Direct',
  gnews: 'Google News',
  web: 'Web',
}

function formatNumber(n: number): string {
  return n.toLocaleString('en-IN')
}

export function CollectedArticlesView({
  onOpenNewWindow,
  onConnectionChange,
}: CollectedArticlesViewProps) {
  const [data, setData] = useState<ArticleCountsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [errorMsg, setErrorMsg] = useState('')
  const [query, setQuery] = useState('')
  const [channelFilter, setChannelFilter] = useState<ChannelFilter>('all')
  const [langFilter, setLangFilter] = useState<LanguageFilter>('All')
  const [groupAggregators, setGroupAggregators] = useState(false)
  const [sortField, setSortField] = useState<SortField>('total')
  const [sortDir, setSortDir] = useState<SortDir>('desc')
  const requestCounter = useRef(0)

  const fetchCounts = useCallback(async () => {
    const id = ++requestCounter.current
    try {
      const res = await fetch('/article-counts')
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const next = (await res.json()) as ArticleCountsResponse
      if (id !== requestCounter.current) return
      setData(next)
      onConnectionChange?.(true)
      setErrorMsg('')
    } catch {
      if (id !== requestCounter.current) return
      onConnectionChange?.(false)
      setErrorMsg('Cannot reach the local dashboard server. Reopen News Dashboard.')
    } finally {
      if (id === requestCounter.current) setLoading(false)
    }
  }, [onConnectionChange])

  useEffect(() => {
    void fetchCounts()
  }, [fetchCounts])

  useEffect(() => {
    const ms = data?.latest_sweep?.state === 'Running' ? 3000 : 10000
    const timer = window.setInterval(() => {
      void fetchCounts()
    }, ms)
    return () => window.clearInterval(timer)
  }, [data?.latest_sweep?.state, fetchCounts])

  const rows = useMemo<TableRow[]>(() => {
    if (!data) return []
    const base: TableRow[] = []

    for (const item of data.publishers) {
      if (groupAggregators && (item.channel === 'gnews' || item.channel === 'web')) {
        continue
      }
      const name = getPublisherName(item.source)
      base.push({
        source: item.source,
        name,
        initials: getPublisherInitials(name),
        language: getPublisherLanguage(item.source),
        channel: item.channel,
        total: item.total,
        added: item.added,
      })
    }

    if (groupAggregators) {
      if (data.groups.gnews.total > 0 || data.groups.gnews.added != null) {
        base.push({
          source: 'gnews',
          name: 'Google News',
          initials: 'GN',
          language: 'Mixed',
          channel: 'gnews',
          total: data.groups.gnews.total,
          added: data.groups.gnews.added,
          subCount: data.groups.gnews.publishers,
        })
      }
      if (data.groups.web.total > 0 || data.groups.web.added != null) {
        base.push({
          source: 'web',
          name: 'Web & Blogs',
          initials: 'WB',
          language: 'Mixed',
          channel: 'web',
          total: data.groups.web.total,
          added: data.groups.web.added,
          subCount: data.groups.web.publishers,
        })
      }
    }

    return base
  }, [data, groupAggregators])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    const list = rows.filter((row) => {
      const matchesQuery =
        !q ||
        row.name.toLowerCase().includes(q) ||
        row.source.toLowerCase().includes(q) ||
        CHANNEL_LABELS[row.channel].toLowerCase().includes(q)
      const matchesChannel = channelFilter === 'all' || row.channel === channelFilter
      const matchesLang = langFilter === 'All' || row.language === langFilter
      return matchesQuery && matchesChannel && matchesLang
    })

    const dir = sortDir === 'asc' ? 1 : -1
    return [...list].sort((a, b) => {
      if (sortField === 'name') {
        return a.name.localeCompare(b.name) * dir
      }
      if (sortField === 'language') {
        const cmp = a.language.localeCompare(b.language)
        return (cmp !== 0 ? cmp : a.name.localeCompare(b.name)) * dir
      }
      if (sortField === 'added') {
        const av = a.added ?? -1
        const bv = b.added ?? -1
        if (av !== bv) return (av - bv) * dir
        return b.total - a.total
      }
      if (a.total !== b.total) return (a.total - b.total) * dir
      return a.name.localeCompare(b.name)
    })
  }, [rows, query, channelFilter, langFilter, sortField, sortDir])

  const visibleTotal = useMemo(
    () => filtered.reduce((acc, r) => acc + r.total, 0),
    [filtered],
  )
  const visibleAdded = useMemo(() => {
    const hasAny = filtered.some((r) => r.added != null)
    if (!hasAny) return null
    return filtered.reduce((acc, r) => acc + (r.added ?? 0), 0)
  }, [filtered])

  const totalDenominator = data?.total || 1
  const maxRowTotal = useMemo(
    () => Math.max(1, ...filtered.map((r) => r.total)),
    [filtered],
  )

  const toggleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDir((prev) => (prev === 'desc' ? 'asc' : 'desc'))
    } else {
      setSortField(field)
      setSortDir(field === 'name' || field === 'language' ? 'asc' : 'desc')
    }
  }

  const renderSortIcon = (field: SortField) => {
    if (sortField !== field) {
      return <ArrowUpDown className="h-3 w-3 opacity-45" aria-hidden="true" />
    }
    return sortDir === 'asc' ? (
      <ArrowUp className="h-3 w-3" style={{ color: 'var(--primary)' }} aria-hidden="true" />
    ) : (
      <ArrowDown className="h-3 w-3" style={{ color: 'var(--primary)' }} aria-hidden="true" />
    )
  }

  const latestSweep = data?.latest_sweep

  return (
    <div className="space-y-7">
      {errorMsg && (
        <div
          role="alert"
          className="rounded-md border px-4 py-3 text-sm font-medium"
          style={{
            borderColor: 'var(--danger)',
            backgroundColor: 'var(--danger-soft)',
            color: 'var(--danger)',
          }}
        >
          {errorMsg}
        </div>
      )}

      {/* Header + KPI Strip */}
      <section
        aria-label="Collected articles summary"
        className="grid grid-cols-1 border lg:grid-cols-12"
        style={{
          borderColor: 'var(--border)',
          backgroundColor: 'var(--surface)',
        }}
      >
        <div className="flex flex-col justify-between gap-4 p-5 sm:p-6 lg:col-span-6">
          <div>
            <div className="flex items-center gap-2">
              <PeachBlossomMark
                className="h-4 w-4 shrink-0"
                style={{ color: 'var(--secondary)' }}
              />
              <span
                className="font-mono-tabular text-xs font-medium uppercase tracking-[0.16em]"
                style={{ color: 'var(--secondary-ink)' }}
              >
                Publisher Ledger · SQLite State
              </span>
            </div>
            <h1 className="font-display mt-2.5 text-3xl font-semibold tracking-tight sm:text-4xl">
              Articles Collected by Publisher
            </h1>
            <p className="mt-2 max-w-xl text-sm leading-relaxed" style={{ color: 'var(--muted)' }}>
              Live count of articles stored in local scraper databases, alongside new articles
              added during the latest sweep.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => void fetchCounts()}
              className="inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-xs font-semibold transition-colors hover:bg-[var(--surface-subtle)]"
              style={{
                borderColor: 'var(--border-strong)',
                backgroundColor: 'var(--surface-raised)',
                color: 'var(--text)',
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} />
              Refresh counts
            </button>

            {onOpenNewWindow && (
              <button
                type="button"
                onClick={onOpenNewWindow}
                className="inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-xs font-semibold transition-colors hover:bg-[var(--surface-subtle)]"
                style={{
                  borderColor: 'var(--border-strong)',
                  backgroundColor: 'var(--surface-raised)',
                  color: 'var(--text)',
                }}
              >
                <ExternalLink className="h-3.5 w-3.5" style={{ color: 'var(--primary)' }} strokeWidth={1.75} />
                Open in new window
              </button>
            )}
          </div>
        </div>

        <div
          className="grid grid-cols-3 border-t lg:col-span-6 lg:border-t-0 lg:border-l"
          style={{ borderColor: 'var(--border)' }}
        >
          <div className="flex flex-col justify-between p-5 sm:p-6">
            <span
              className="font-mono-tabular text-[11px] uppercase tracking-[0.12em]"
              style={{ color: 'var(--muted)' }}
            >
              Total Articles
            </span>
            <div className="mt-3">
              <strong
                className="font-mono-tabular block text-2xl font-semibold tracking-tight sm:text-3xl"
                style={{ color: 'var(--primary)' }}
              >
                {data ? formatNumber(data.total) : '—'}
              </strong>
              <span className="mt-1 block text-xs" style={{ color: 'var(--muted)' }}>
                Across all DBs
              </span>
            </div>
          </div>

          <div
            className="flex flex-col justify-between border-l p-5 sm:p-6"
            style={{ borderColor: 'var(--border)' }}
          >
            <span
              className="font-mono-tabular text-[11px] uppercase tracking-[0.12em]"
              style={{ color: 'var(--muted)' }}
            >
              Publishers
            </span>
            <div className="mt-3">
              <strong
                className="font-mono-tabular block text-2xl font-semibold tracking-tight sm:text-3xl"
                style={{ color: 'var(--text)' }}
              >
                {data ? formatNumber(data.publisher_count) : '—'}
              </strong>
              <span className="mt-1 block text-xs" style={{ color: 'var(--muted)' }}>
                {data ? `${data.primary_count} direct wires` : 'Loading…'}
              </span>
            </div>
          </div>

          <div
            className="flex flex-col justify-between border-l p-5 sm:p-6"
            style={{ borderColor: 'var(--border)' }}
          >
            <div className="flex items-center justify-between gap-2">
              <span
                className="font-mono-tabular text-[11px] uppercase tracking-[0.12em]"
                style={{ color: 'var(--muted)' }}
              >
                Latest Sweep
              </span>
              {latestSweep && <StatusBadge status={latestSweep.state} />}
            </div>
            <div className="mt-3">
              <strong
                className="font-mono-tabular block text-2xl font-semibold tracking-tight sm:text-3xl"
                style={{
                  color:
                    latestSweep && latestSweep.added_total > 0
                      ? 'var(--primary)'
                      : 'var(--text)',
                }}
              >
                {latestSweep ? `+${formatNumber(latestSweep.added_total)}` : '—'}
              </strong>
              <span className="mt-1 block text-xs" style={{ color: 'var(--muted)' }}>
                {latestSweep
                  ? new Date(latestSweep.start * 1000).toLocaleDateString('en-GB', {
                      day: 'numeric',
                      month: 'short',
                      year: 'numeric',
                    })
                  : 'No sweep logs yet'}
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Publisher Breakdown Table */}
      <section
        aria-label="Collected articles by publisher"
        className="border"
        style={{
          borderColor: 'var(--border)',
          backgroundColor: 'var(--surface)',
        }}
      >
        {/* Toolbar */}
        <div
          className="flex flex-col gap-3 border-b px-5 py-4 xl:flex-row xl:items-center xl:justify-between xl:px-6"
          style={{ borderColor: 'var(--border)' }}
        >
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="font-display text-lg font-semibold tracking-tight sm:text-xl">
              Publisher Breakdown
            </h2>
            <span
              className="font-mono-tabular rounded-full px-2.5 py-0.5 text-xs font-semibold"
              style={{
                backgroundColor: 'var(--primary-soft)',
                color: 'var(--primary-ink)',
              }}
            >
              {filtered.length} / {rows.length}
            </span>

            {/* Channel filter pills */}
            <div
              className="flex items-center gap-1 rounded-md border p-0.5"
              style={{
                borderColor: 'var(--border)',
                backgroundColor: 'var(--surface-subtle)',
              }}
              role="group"
              aria-label="Filter by channel"
            >
              {(
                [
                  { id: 'all', label: 'All' },
                  { id: 'primary', label: 'Direct' },
                  { id: 'gnews', label: 'Google News' },
                  { id: 'web', label: 'Web' },
                ] as const
              ).map((item) => {
                const active = channelFilter === item.id
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setChannelFilter(item.id)}
                    className="rounded px-2.5 py-1 text-xs font-medium transition-colors"
                    style={{
                      backgroundColor: active ? 'var(--surface-raised)' : 'transparent',
                      color: active ? 'var(--text)' : 'var(--muted)',
                      boxShadow: active ? 'var(--shadow-hairline)' : 'none',
                    }}
                  >
                    {item.label}
                  </button>
                )
              })}
            </div>

            {/* Language quick pills */}
            <div
              className="flex items-center gap-1 rounded-md border p-0.5"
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

          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <button
              type="button"
              onClick={() => setGroupAggregators((v) => !v)}
              aria-pressed={groupAggregators}
              className="inline-flex h-9 items-center gap-1.5 rounded-md border px-3 text-xs font-semibold transition-colors"
              style={{
                borderColor: groupAggregators ? 'var(--primary)' : 'var(--border-strong)',
                backgroundColor: groupAggregators
                  ? 'var(--primary-soft)'
                  : 'var(--surface-raised)',
                color: groupAggregators ? 'var(--primary-ink)' : 'var(--text)',
              }}
            >
              <Layers className="h-3.5 w-3.5" strokeWidth={1.75} />
              {groupAggregators ? 'Grouped GNews/Web' : 'Group GNews & Web'}
            </button>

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
                aria-label="Search publishers"
                className="w-full bg-transparent text-sm outline-none sm:w-52"
                style={{ color: 'var(--text)' }}
              />
            </label>
          </div>
        </div>

        {/* Desktop Table */}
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
                <th className="w-14 py-3 pl-6 pr-2 font-semibold">#</th>
                <th className="py-3 px-3 font-semibold">
                  <button
                    type="button"
                    onClick={() => toggleSort('name')}
                    className="inline-flex items-center gap-1.5 uppercase tracking-[0.08em] hover:text-[var(--text)]"
                  >
                    Publisher
                    {renderSortIcon('name')}
                  </button>
                </th>
                <th className="py-3 px-3 font-semibold">
                  <button
                    type="button"
                    onClick={() => toggleSort('language')}
                    className="inline-flex items-center gap-1.5 uppercase tracking-[0.08em] hover:text-[var(--text)]"
                  >
                    Language
                    {renderSortIcon('language')}
                  </button>
                </th>
                <th className="py-3 px-3 text-right font-semibold">
                  <button
                    type="button"
                    onClick={() => toggleSort('added')}
                    className="inline-flex items-center justify-end gap-1.5 uppercase tracking-[0.08em] hover:text-[var(--text)]"
                  >
                    Latest Sweep
                    {renderSortIcon('added')}
                  </button>
                </th>
                <th className="py-3 px-3 text-right font-semibold">
                  <button
                    type="button"
                    onClick={() => toggleSort('total')}
                    className="inline-flex items-center justify-end gap-1.5 uppercase tracking-[0.08em] hover:text-[var(--text)]"
                  >
                    Articles Collected
                    {renderSortIcon('total')}
                  </button>
                </th>
                <th className="w-52 py-3 pl-3 pr-6 font-semibold">Share</th>
              </tr>
            </thead>
            <tbody>
              {loading && !data ? (
                <tr>
                  <td
                    colSpan={6}
                    className="py-14 text-center text-sm"
                    style={{ color: 'var(--muted)' }}
                  >
                    Counting articles across local databases…
                  </td>
                </tr>
              ) : filtered.length === 0 ? (
                <tr>
                  <td
                    colSpan={6}
                    className="py-12 text-center text-sm"
                    style={{ color: 'var(--muted)' }}
                  >
                    No publishers match these filters.
                  </td>
                </tr>
              ) : (
                filtered.map((row, idx) => {
                  const swatch = AVATAR_SWATCHES[idx % AVATAR_SWATCHES.length]
                  const sharePct = (row.total / totalDenominator) * 100
                  const barPct = Math.max(2, Math.round((row.total / maxRowTotal) * 100))

                  return (
                    <tr
                      key={row.source}
                      className="border-b transition-colors hover:bg-[var(--surface-subtle)]"
                      style={{ borderColor: 'var(--border)' }}
                    >
                      <td
                        className="font-mono-tabular py-3 pl-6 pr-2 text-xs"
                        style={{ color: 'var(--muted)' }}
                      >
                        {idx + 1}
                      </td>
                      <td className="py-3 px-3">
                        <div className="flex items-center gap-3">
                          <span
                            className="font-mono-tabular grid h-8 w-8 shrink-0 place-items-center rounded-md text-xs font-bold"
                            style={{ backgroundColor: swatch.bg, color: swatch.fg }}
                          >
                            {row.initials}
                          </span>
                          <div>
                            <div className="flex items-center gap-2">
                              <span className="font-semibold" style={{ color: 'var(--text)' }}>
                                {row.name}
                              </span>
                              {row.channel !== 'primary' && (
                                <span
                                  className="rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
                                  style={{
                                    backgroundColor: 'var(--surface-subtle)',
                                    color: 'var(--muted)',
                                    border: '1px solid var(--border)',
                                  }}
                                >
                                  {CHANNEL_LABELS[row.channel]}
                                  {row.subCount ? ` · ${row.subCount}` : ''}
                                </span>
                              )}
                            </div>
                            <span
                              className="font-mono-tabular block text-[11px]"
                              style={{ color: 'var(--muted)' }}
                            >
                              {row.source}
                            </span>
                          </div>
                        </div>
                      </td>
                      <td
                        className="py-3 px-3 text-xs font-medium"
                        style={{ color: 'var(--text-secondary)' }}
                      >
                        {row.language}
                      </td>
                      <td className="font-mono-tabular py-3 px-3 text-right text-xs font-semibold">
                        {row.added == null ? (
                          <span style={{ color: 'var(--muted)' }}>—</span>
                        ) : row.added > 0 ? (
                          <span style={{ color: 'var(--primary)' }}>
                            +{formatNumber(row.added)}
                          </span>
                        ) : (
                          <span style={{ color: 'var(--muted)' }}>0</span>
                        )}
                      </td>
                      <td
                        className="font-mono-tabular py-3 px-3 text-right font-semibold"
                        style={{ color: 'var(--text)' }}
                      >
                        {formatNumber(row.total)}
                      </td>
                      <td className="py-3 pl-3 pr-6">
                        <div className="flex items-center gap-2.5">
                          <div
                            className="h-2 flex-1 overflow-hidden rounded-full border"
                            style={{
                              backgroundColor: 'var(--surface-subtle)',
                              borderColor: 'var(--border)',
                            }}
                          >
                            <div
                              className="h-full rounded-full"
                              style={{
                                width: `${barPct}%`,
                                backgroundColor: 'var(--primary)',
                              }}
                            />
                          </div>
                          <span
                            className="font-mono-tabular w-12 text-right text-xs"
                            style={{ color: 'var(--muted)' }}
                          >
                            {sharePct >= 0.1 ? `${sharePct.toFixed(1)}%` : '<0.1%'}
                          </span>
                        </div>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
            {filtered.length > 0 && (
              <tfoot>
                <tr
                  className="border-t font-semibold"
                  style={{
                    borderColor: 'var(--border-strong)',
                    backgroundColor: 'var(--surface-subtle)',
                  }}
                >
                  <td className="py-3.5 pl-6 pr-2 text-xs" style={{ color: 'var(--muted)' }}>
                    Σ
                  </td>
                  <td className="py-3.5 px-3 text-sm" style={{ color: 'var(--text)' }}>
                    Total ({filtered.length} publisher{filtered.length === 1 ? '' : 's'})
                  </td>
                  <td className="py-3.5 px-3" />
                  <td
                    className="font-mono-tabular py-3.5 px-3 text-right text-xs"
                    style={{ color: 'var(--primary)' }}
                  >
                    {visibleAdded == null ? '—' : `+${formatNumber(visibleAdded)}`}
                  </td>
                  <td
                    className="font-mono-tabular py-3.5 px-3 text-right text-sm"
                    style={{ color: 'var(--text)' }}
                  >
                    {formatNumber(visibleTotal)}
                  </td>
                  <td
                    className="font-mono-tabular py-3.5 pl-3 pr-6 text-right text-xs"
                    style={{ color: 'var(--muted)' }}
                  >
                    {((visibleTotal / totalDenominator) * 100).toFixed(1)}%
                  </td>
                </tr>
              </tfoot>
            )}
          </table>
        </div>

        {/* Mobile Card List (< 768px) */}
        <div className="divide-y md:hidden" style={{ borderColor: 'var(--border)' }}>
          {filtered.length === 0 ? (
            <p className="px-4 py-10 text-center text-sm" style={{ color: 'var(--muted)' }}>
              {loading && !data
                ? 'Counting articles across local databases…'
                : 'No publishers match these filters.'}
            </p>
          ) : (
            filtered.map((row, idx) => {
              const swatch = AVATAR_SWATCHES[idx % AVATAR_SWATCHES.length]
              return (
                <div
                  key={row.source}
                  className="flex items-center justify-between gap-3 px-4 py-3.5"
                  style={{ borderColor: 'var(--border)' }}
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span
                      className="font-mono-tabular grid h-8 w-8 shrink-0 place-items-center rounded text-xs font-bold"
                      style={{ backgroundColor: swatch.bg, color: swatch.fg }}
                    >
                      {row.initials}
                    </span>
                    <div className="min-w-0">
                      <div className="truncate font-semibold" style={{ color: 'var(--text)' }}>
                        {row.name}
                      </div>
                      <div
                        className="font-mono-tabular truncate text-[11px]"
                        style={{ color: 'var(--muted)' }}
                      >
                        {row.language} · {row.source}
                      </div>
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    <div
                      className="font-mono-tabular text-sm font-semibold"
                      style={{ color: 'var(--text)' }}
                    >
                      {formatNumber(row.total)}
                    </div>
                    <div
                      className="font-mono-tabular text-[11px]"
                      style={{
                        color: row.added && row.added > 0 ? 'var(--primary)' : 'var(--muted)',
                      }}
                    >
                      {row.added == null ? '—' : `+${formatNumber(row.added)}`}
                    </div>
                  </div>
                </div>
              )
            })
          )}
        </div>
      </section>
    </div>
  )
}

export function CollectedArticlesWindow({
  theme,
  onToggleTheme,
}: CollectedArticlesWindowProps) {
  const [connected, setConnected] = useState(true)

  useEffect(() => {
    document.title = 'Collected Articles · Kumbh Monitor'
  }, [])

  return (
    <div className="min-h-screen flex flex-col">
      <header
        className="sticky top-0 z-30 border-b backdrop-blur-md"
        style={{
          borderColor: 'var(--border)',
          backgroundColor:
            theme === 'dark'
              ? 'oklch(0.185 0.013 170 / 0.88)'
              : 'oklch(0.975 0.011 92 / 0.88)',
        }}
      >
        <div className="flex h-16 w-full items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <HankoCrest
              className="h-8 w-8 shrink-0"
              style={{ color: 'var(--primary)' }}
            />
            <div>
              <span className="font-display text-lg font-semibold tracking-tight">
                Kumbh Monitor
              </span>
              <span
                className="font-mono-tabular ml-2.5 hidden rounded border px-2 py-0.5 text-[11px] uppercase tracking-[0.1em] sm:inline-block"
                style={{
                  borderColor: 'var(--border)',
                  backgroundColor: 'var(--surface-subtle)',
                  color: 'var(--muted)',
                }}
              >
                Collected Articles
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={onToggleTheme}
              aria-label={`Switch to ${theme === 'light' ? 'Lantern Night' : 'Washi Daylight'} mode`}
              title={theme === 'light' ? 'Lantern Night mode' : 'Washi Daylight mode'}
              className="inline-flex h-8 w-8 items-center justify-center rounded-md border transition-colors hover:bg-[var(--surface-subtle)]"
              style={{
                borderColor: 'var(--border)',
                color: 'var(--text-secondary)',
              }}
            >
              {theme === 'light' ? (
                <Moon className="h-4 w-4" strokeWidth={1.75} />
              ) : (
                <Sun className="h-4 w-4" strokeWidth={1.75} />
              )}
            </button>

            <span
              className="font-mono-tabular hidden items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium sm:inline-flex"
              style={{
                borderColor: 'var(--border)',
                backgroundColor: 'var(--surface)',
                color: connected ? 'var(--primary-ink)' : 'var(--danger)',
              }}
            >
              <span
                className="h-1.5 w-1.5 rounded-full"
                style={{
                  backgroundColor: connected ? 'var(--primary)' : 'var(--danger)',
                }}
              />
              {connected ? 'Local server' : 'Disconnected'}
            </span>
          </div>
        </div>
      </header>

      <main className="w-full flex-1 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        <CollectedArticlesView onConnectionChange={setConnected} />
      </main>
    </div>
  )
}
