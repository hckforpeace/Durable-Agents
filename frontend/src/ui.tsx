import type { ReactNode } from 'react'
import type { RunStatus } from './api'

export function Panel({ children }: { children: ReactNode }) {
  return <div className="rounded-lg border border-neutral-800 bg-neutral-900/40">{children}</div>
}

export function Empty({
  title,
  hint,
  children,
}: {
  title: string
  hint?: string
  children?: ReactNode
}) {
  return (
    <div className="rounded-lg border border-dashed border-neutral-800 px-6 py-12 text-center">
      <p className="text-neutral-300">{title}</p>
      {hint && <p className="mt-1 text-sm text-neutral-500">{hint}</p>}
      {children}
    </div>
  )
}

export function Loading() {
  return <p className="py-12 text-center text-sm text-neutral-500">Loading…</p>
}

export function Failed({ error }: { error: unknown }) {
  const message = error instanceof Error ? error.message : 'Something went wrong'
  return (
    <div className="rounded-lg border border-red-900/60 bg-red-950/30 px-4 py-3 text-sm text-red-200">
      {message}
    </div>
  )
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['second', 60],
  ['minute', 60],
  ['hour', 24],
  ['day', 7],
  ['week', 4.35],
  ['month', 12],
  ['year', Infinity],
]

const relative = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })

export function timeAgo(iso: string) {
  let amount = (Date.parse(iso) - Date.now()) / 1000
  for (const [unit, span] of UNITS) {
    if (Math.abs(amount) < span) return relative.format(Math.round(amount), unit)
    amount /= span
  }
  return iso
}

const statusColours: Record<RunStatus, string> = {
  pending: 'bg-neutral-800 text-neutral-300',
  running: 'bg-sky-950 text-sky-300',
  paused: 'bg-amber-950 text-amber-300',
  completed: 'bg-emerald-950 text-emerald-300',
  failed: 'bg-red-950 text-red-300',
  cancelled: 'bg-neutral-800 text-neutral-400',
}

export function StatusBadge({ status }: { status: RunStatus }) {
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${statusColours[status]}`}>
      {status}
    </span>
  )
}
