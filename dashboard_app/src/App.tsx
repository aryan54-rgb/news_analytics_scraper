import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { MotionConfig, motion } from 'motion/react'
import { Moon, Sun } from 'lucide-react'
import { HankoCrest } from './components/HankoCrest'
import { SanctuaryHero } from './components/SanctuaryHero'
import { PipelineTelemetry } from './components/PipelineTelemetry'
import { ScraperTable } from './components/ScraperTable'
import { RunHistory } from './components/RunHistory'
import {
  CollectedArticlesView,
  CollectedArticlesWindow,
} from './components/CollectedArticlesWindow'
import { ConfirmDialog, ConsoleDialog } from './components/Dialogs'
import { describeJob, getPublisherName } from './lib/scrapers'
import type { DashboardSnapshot, DescribedJob } from './types'

type Tab = 'monitor' | 'history' | 'articles'
type PendingAction = 'refresh' | 'offline' | 'stop' | null

function isArticlesRoute(): boolean {
  const params = new URLSearchParams(window.location.search)
  return window.location.pathname === '/articles' || params.get('window') === 'articles'
}

export default function App() {
  const [articlesWindow] = useState(() => isArticlesRoute())
  const [tab, setTab] = useState<Tab>('monitor')
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    return localStorage.getItem('km-theme') === 'dark' ? 'dark' : 'light'
  })
  const [snapshot, setSnapshot] = useState<DashboardSnapshot | null>(null)
  const [selected, setSelected] = useState<Set<string>>(() => new Set())
  const [connected, setConnected] = useState(false)
  const [errorMsg, setErrorMsg] = useState('')
  const [pending, setPending] = useState(false)
  const [confirmCmd, setConfirmCmd] = useState<PendingAction>(null)
  const [logKey, setLogKey] = useState<string | null>(null)
  const [logText, setLogText] = useState('')

  const initializedSelection = useRef(false)
  const requestCounter = useRef(0)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('km-theme', theme)
  }, [theme])

  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === 'km-theme' && (e.newValue === 'light' || e.newValue === 'dark')) {
        setTheme(e.newValue)
      }
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  const openArticlesWindow = useCallback(() => {
    const win = window.open(
      '/articles',
      'kumbh_collected_articles',
      'popup=yes,width=1060,height=780,resizable=yes,scrollbars=yes',
    )
    if (win) {
      win.focus()
    } else {
      window.open('/articles', '_blank', 'noopener')
    }
  }, [])

  const loadLog = useCallback(async (key: string) => {
    try {
      const res = await fetch(`/log/${key}`)
      if (!res.ok) return
      const txt = (await res.json()) as string
      setLogText(txt || '')
    } catch {
      // Keep last known log text if transient error occurs
    }
  }, [])

  const poll = useCallback(async () => {
    const id = ++requestCounter.current
    try {
      const res = await fetch('/state')
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const next = (await res.json()) as DashboardSnapshot
      if (id !== requestCounter.current) return
      setSnapshot(next)
      setConnected(true)
      if (!initializedSelection.current) {
        const initialKeys = next.run?.selected.length
          ? next.run.selected
          : Object.keys(next.sources)
        setSelected(new Set(initialKeys))
        initializedSelection.current = true
      }
      if (logKey) {
        await loadLog(logKey)
      }
    } catch {
      setConnected(false)
    }
  }, [logKey, loadLog])

  useEffect(() => {
    if (articlesWindow) return
    void poll()
  }, [articlesWindow, poll])

  useEffect(() => {
    if (articlesWindow) return
    const interval = window.setInterval(() => {
      const isRunning = snapshot?.run?.state === 'Running'
      const dialogOpen = Boolean(logKey || confirmCmd)
      if (isRunning || !snapshot || !connected || !dialogOpen) {
        void poll()
      }
    }, 2500)
    return () => window.clearInterval(interval)
  }, [articlesWindow, snapshot, connected, logKey, confirmCmd, poll])

  const runAction = useCallback(
    async (body: { action: string; selected?: string[]; stamp?: string }) => {
      setPending(true)
      setErrorMsg('')
      try {
        const res = await fetch('/action', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        })
        if (!res.ok) {
          const msg = await res.json()
          setErrorMsg(typeof msg === 'string' ? msg : 'Action failed.')
        }
      } catch {
        setErrorMsg('Cannot reach the local dashboard. Reopen News Dashboard.')
      } finally {
        setPending(false)
        await poll()
      }
    },
    [poll],
  )

  const handleOpenLog = useCallback(
    (key: string) => {
      setLogKey(key)
      setLogText('')
      void loadLog(key)
    },
    [loadLog],
  )

  const keys = useMemo(() => Object.keys(snapshot?.sources ?? {}), [snapshot])
  const jobs = useMemo<DescribedJob[]>(() => {
    if (!snapshot) return []
    return keys.map((k) => describeJob(k, snapshot))
  }, [keys, snapshot])

  const jobsMap = useMemo(
    () => Object.fromEntries(jobs.map((j) => [j.key, j])),
    [jobs],
  )

  const activeJobKeys = useMemo(
    () => new Set(Object.keys(snapshot?.run?.jobs ?? {})),
    [snapshot],
  )

  const busy = snapshot?.run?.state === 'Running'
  const collecting = snapshot?.run?.stage === 'Collecting news'
  const stopping = Boolean(snapshot?.run?.stopping)

  const confirmDialogConfig = useMemo(() => {
    if (!confirmCmd) return null
    if (confirmCmd === 'stop') {
      return {
        title: 'Stop collection?',
        description:
          'This stops active scrapers and skips export. Previously committed articles stay saved.',
        confirmLabel: 'Stop collection',
        danger: true,
        selectedNames: undefined,
      }
    }
    if (confirmCmd === 'offline') {
      return {
        title: 'Rebuild saved articles?',
        description:
          'Use saved articles only. The pipeline will reuse saved translations and create new CSVs and an Excel workbook. No paid translation jobs will run.',
        confirmLabel: 'Rebuild offline',
        danger: false,
        selectedNames: undefined,
      }
    }
    return {
      title: `Run ${selected.size} scraper${selected.size === 1 ? '' : 's'}?`,
      description:
        'Collect news online and update the scraper databases. This may take hours. The pipeline will reuse saved translations and create new CSVs and an Excel workbook. No paid translation jobs will run.',
      confirmLabel: 'Start collection',
      danger: false,
      selectedNames: [...selected].map((k) => getPublisherName(k)),
    }
  }, [confirmCmd, selected])

  if (articlesWindow) {
    return (
      <MotionConfig reducedMotion="user">
        <CollectedArticlesWindow
          theme={theme}
          onToggleTheme={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
        />
      </MotionConfig>
    )
  }

  return (
    <MotionConfig reducedMotion="user">
      <div className="min-h-screen flex flex-col">
        {/* Top Swiss Editorial Masthead */}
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
            <div className="flex items-center gap-6">
              <div className="flex items-center gap-2.5">
                <HankoCrest
                  className="h-8 w-8 shrink-0"
                  style={{ color: 'var(--primary)' }}
                />
                <span className="font-display text-lg font-semibold tracking-tight">
                  Kumbh Monitor
                </span>
              </div>

              <nav className="flex h-16 items-stretch gap-5" aria-label="Dashboard sections">
                {(
                  [
                    { id: 'monitor', label: 'Scrapers' },
                    { id: 'history', label: 'Run History' },
                    { id: 'articles', label: 'Article Counts' },
                  ] as const
                ).map((item) => {
                  const active = tab === item.id
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setTab(item.id)}
                      className="relative flex items-center px-1 text-sm font-semibold transition-colors"
                      style={{
                        color: active ? 'var(--text)' : 'var(--muted)',
                      }}
                    >
                      {item.label}
                      {active && (
                        <motion.span
                          layoutId="nav-underline"
                          className="absolute inset-x-0 bottom-0 h-0.5"
                          style={{ backgroundColor: 'var(--primary)' }}
                          transition={{ type: 'spring', stiffness: 420, damping: 36 }}
                        />
                      )}
                    </button>
                  )
                })}
              </nav>
            </div>

            <div className="flex items-center gap-3">
              {/* Theme toggle: Washi Daylight / Lantern Night */}
              <button
                type="button"
                onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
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

              {/* Connection status */}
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

        {/* Main 12-col Swiss Workspace */}
        <main className="w-full flex-1 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
          {errorMsg && (
            <div
              role="alert"
              className="mb-6 rounded-md border px-4 py-3 text-sm font-medium"
              style={{
                borderColor: 'var(--danger)',
                backgroundColor: 'var(--danger-soft)',
                color: 'var(--danger)',
              }}
            >
              {errorMsg}
            </div>
          )}

          {tab === 'monitor' ? (
            <div className="space-y-0">
              <SanctuaryHero
                theme={theme}
                since={snapshot?.since ?? ''}
                today={snapshot?.today ?? ''}
                busy={Boolean(busy)}
                stopping={stopping}
                collecting={collecting}
                selectedCount={selected.size}
                pending={pending}
                connected={connected}
                onStartOrStop={() => setConfirmCmd(busy ? 'stop' : 'refresh')}
                onRebuildOffline={() => setConfirmCmd('offline')}
              />

              {snapshot && (
                <>
                  <PipelineTelemetry
                    snapshot={snapshot}
                    selected={selected}
                    jobsMap={jobsMap}
                    onOpenPipelineLog={() => handleOpenLog('pipeline')}
                  />

                  <div className="mt-7">
                    <ScraperTable
                      jobs={jobs}
                      selected={selected}
                      busy={Boolean(busy)}
                      activeJobKeys={activeJobKeys}
                      onToggleOne={(key, checked) => {
                        setSelected((prev) => {
                          const next = new Set(prev)
                          if (checked) next.add(key)
                          else next.delete(key)
                          return next
                        })
                      }}
                      onToggleAllVisible={(visibleKeys, checked) => {
                        setSelected((prev) => {
                          const next = new Set(prev)
                          for (const key of visibleKeys) {
                            if (checked) next.add(key)
                            else next.delete(key)
                          }
                          return next
                        })
                      }}
                      onOpenLog={handleOpenLog}
                    />
                  </div>
                </>
              )}
            </div>
          ) : tab === 'history' ? (
            <RunHistory
              history={snapshot?.history ?? []}
              onOpenResults={(stamp) => {
                void runAction({ action: 'open', stamp })
              }}
            />
          ) : (
            <CollectedArticlesView onOpenNewWindow={openArticlesWindow} />
          )}
        </main>

        {/* Dialogs */}
        <ConfirmDialog
          open={Boolean(confirmDialogConfig)}
          title={confirmDialogConfig?.title ?? ''}
          description={confirmDialogConfig?.description ?? ''}
          selectedNames={confirmDialogConfig?.selectedNames}
          confirmLabel={confirmDialogConfig?.confirmLabel ?? 'Start'}
          danger={confirmDialogConfig?.danger}
          onClose={() => setConfirmCmd(null)}
          onConfirm={() => {
            const cmd = confirmCmd
            setConfirmCmd(null)
            if (cmd) {
              void runAction({ action: cmd, selected: [...selected] })
            }
          }}
        />

        <ConsoleDialog
          open={Boolean(logKey)}
          title={logKey === 'pipeline' || !logKey ? 'Pipeline log' : getPublisherName(logKey)}
          content={logText}
          onClose={() => setLogKey(null)}
        />
      </div>
    </MotionConfig>
  )
}
