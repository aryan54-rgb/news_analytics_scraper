import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'

interface ConfirmDialogProps {
  open: boolean
  title: string
  description: string
  selectedNames?: string[]
  confirmLabel: string
  danger?: boolean
  onConfirm: () => void
  onClose: () => void
}

export function ConfirmDialog({
  open,
  title,
  description,
  selectedNames,
  confirmLabel,
  danger = false,
  onConfirm,
  onClose,
}: ConfirmDialogProps) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const el = ref.current
    if (!el) return
    if (open && !el.open) el.showModal()
    else if (!open && el.open) el.close()
  }, [open])

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === ref.current) onClose()
      }}
      className="m-auto w-[min(580px,92vw)] rounded-xl border p-0 backdrop:bg-black/45"
      style={{
        borderColor: 'var(--border-strong)',
        backgroundColor: 'var(--surface-raised)',
        color: 'var(--text)',
        boxShadow: 'var(--shadow-dialog)',
      }}
    >
      <div
        className="flex items-center justify-between border-b px-6 py-4"
        style={{ borderColor: 'var(--border)' }}
      >
        <h2 className="font-display text-xl font-semibold">{title}</h2>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close dialog"
          className="inline-flex h-8 w-8 items-center justify-center rounded-md transition-colors hover:bg-[var(--surface-subtle)]"
          style={{ color: 'var(--muted)' }}
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="space-y-4 px-6 py-5 text-sm leading-relaxed">
        <p style={{ color: 'var(--text-secondary)' }}>{description}</p>
        {selectedNames && selectedNames.length > 0 && (
          <div
            className="flex flex-wrap gap-1.5 rounded-lg border p-3"
            style={{
              borderColor: 'var(--border)',
              backgroundColor: 'var(--surface-subtle)',
            }}
          >
            {selectedNames.map((name) => (
              <span
                key={name}
                className="rounded-md px-2 py-0.5 text-xs font-medium"
                style={{
                  backgroundColor: 'var(--surface-raised)',
                  color: 'var(--text)',
                  border: '1px solid var(--border)',
                }}
              >
                {name}
              </span>
            ))}
          </div>
        )}
      </div>

      <div
        className="flex items-center justify-end gap-2.5 border-t px-6 py-4"
        style={{
          borderColor: 'var(--border)',
          backgroundColor: 'var(--surface-subtle)',
        }}
      >
        <button
          type="button"
          onClick={onClose}
          className="h-9 rounded-md border px-4 text-sm font-medium transition-colors hover:bg-[var(--surface-raised)]"
          style={{
            borderColor: 'var(--border-strong)',
            color: 'var(--text)',
          }}
        >
          Cancel
        </button>
        <button
          type="button"
          onClick={onConfirm}
          className="h-9 rounded-md px-4 text-sm font-semibold transition-colors"
          style={{
            backgroundColor: danger ? 'var(--danger)' : 'var(--primary)',
            color: danger ? '#ffffff' : 'var(--primary-fg)',
          }}
        >
          {confirmLabel}
        </button>
      </div>
    </dialog>
  )
}

interface ConsoleDialogProps {
  open: boolean
  title: string
  content: string
  onClose: () => void
}

export function ConsoleDialog({ open, title, content, onClose }: ConsoleDialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const preRef = useRef<HTMLPreElement>(null)

  useEffect(() => {
    const el = ref.current
    if (!el) return
    if (open && !el.open) el.showModal()
    else if (!open && el.open) el.close()
  }, [open])

  useEffect(() => {
    if (open && preRef.current) {
      preRef.current.scrollTop = preRef.current.scrollHeight
    }
  }, [content, open])

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === ref.current) onClose()
      }}
      className="m-auto w-[min(760px,94vw)] rounded-xl border p-0 backdrop:bg-black/50"
      style={{
        borderColor: 'var(--border-strong)',
        backgroundColor: 'var(--surface-raised)',
        color: 'var(--text)',
        boxShadow: 'var(--shadow-dialog)',
      }}
    >
      <div
        className="flex items-center justify-between border-b px-6 py-4"
        style={{ borderColor: 'var(--border)' }}
      >
        <div>
          <span
            className="font-mono-tabular block text-[11px] uppercase tracking-[0.12em]"
            style={{ color: 'var(--muted)' }}
          >
            Live Output Stream
          </span>
          <h2 className="font-display text-xl font-semibold">{title}</h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close log"
          className="inline-flex h-8 w-8 items-center justify-center rounded-md transition-colors hover:bg-[var(--surface-subtle)]"
          style={{ color: 'var(--muted)' }}
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="p-5">
        <pre
          ref={preRef}
          className="font-mono-tabular max-h-[58vh] overflow-auto rounded-lg p-4 text-xs leading-relaxed whitespace-pre-wrap break-words"
          style={{
            backgroundColor: 'var(--console-bg)',
            color: 'var(--console-fg)',
          }}
        >
          {content || 'Waiting for output…'}
        </pre>
      </div>
    </dialog>
  )
}
