/**
 * Live state of runs (one run = one chat request), fed by the backend's
 * Server-Sent Events stream: GET /api/runs/{id}/stream.
 *
 * The stream replays every event from the beginning (also for finished runs),
 * so the same code path serves live and historic runs. Events are de-duplicated
 * by id because EventSource reconnects replay the backlog.
 */
import { useSyncExternalStore } from 'react'
import type { GuardrailReport, InputRequest, RunStatus, TraceEvent } from './types'

export interface RunState {
  id: string
  events: TraceEvent[]
  status: RunStatus | 'connecting'
  pendingInput: InputRequest | null
  finalResponse?: string
  handledBy?: string
  error?: string
  state?: Record<string, any>
  guardrails?: GuardrailReport
  startedAt?: number
  endedAt?: number
  /** false while the live stream is disconnected (server stopped / network) */
  connected?: boolean
}

const INTERRUPTED = 'پردازش این پیام با توقف سرور قطع شد؛ دوباره ارسال کنید.'

function isLive(run: RunState) {
  return run.status === 'connecting' || run.status === 'running' || run.status === 'waiting_input'
}

const runs = new Map<string, RunState>()
const sources = new Map<string, EventSource>()
const seen = new Map<string, Set<string>>()
const listeners = new Set<() => void>()
const completionHandlers = new Set<(run: RunState) => void>()

function notify() {
  listeners.forEach((l) => l())
}

function reduce(run: RunState, event: TraceEvent): RunState {
  const events = [...run.events, event]
  const next: RunState = { ...run, events }
  switch (event.type) {
    case 'run_started':
      next.status = 'running'
      next.startedAt = event.ts
      break
    case 'input_requested':
      next.status = 'waiting_input'
      next.pendingInput = event.data as InputRequest
      break
    case 'input_received':
    case 'input_timeout':
      next.status = 'running'
      next.pendingInput = null
      break
    case 'run_completed':
      next.status = 'completed'
      next.pendingInput = null
      next.finalResponse = event.data.final_response
      next.handledBy = event.data.handled_by
      next.state = event.data.state
      next.guardrails = event.data.guardrails
      next.endedAt = event.ts
      break
    case 'run_failed':
      next.status = 'failed'
      next.pendingInput = null
      next.error = event.data.error
      next.endedAt = event.ts
      break
    default:
      if (next.status === 'connecting') next.status = 'running'
  }
  return next
}

/** Start following a run (no-op if already followed). */
export function followRun(runId: string) {
  if (runs.has(runId)) return
  runs.set(runId, { id: runId, events: [], status: 'connecting', pendingInput: null })
  seen.set(runId, new Set())
  notify()

  const source = new EventSource(`/api/runs/${runId}/stream`)
  sources.set(runId, source)

  // Batch events that arrive together (the backlog) into a single render.
  let queue: TraceEvent[] = []
  let scheduled = false
  const flush = () => {
    scheduled = false
    let run = runs.get(runId)
    if (!run) return
    if (run.connected === false) run = { ...run, connected: true }
    for (const ev of queue) run = reduce(run, ev)
    queue = []
    runs.set(runId, run)
    notify()
    if (run.status === 'completed' || run.status === 'failed') {
      completionHandlers.forEach((h) => h(run))
    }
  }

  source.onmessage = (msg) => {
    const event = JSON.parse(msg.data) as TraceEvent
    const ids = seen.get(runId)!
    if (ids.has(event.id)) return
    ids.add(event.id)
    queue.push(event)
    if (!scheduled) {
      scheduled = true
      setTimeout(flush, 30) // not rAF: it pauses in background tabs
    }
  }
  source.addEventListener('end', () => {
    source.close()
    sources.delete(runId)
  })
  source.onopen = () => {
    const run = runs.get(runId)
    if (run && run.connected === false) {
      runs.set(runId, { ...run, connected: true })
      notify()
    }
  }
  source.onerror = () => {
    const run = runs.get(runId)
    if (!run || !isLive(run)) return
    if (source.readyState !== EventSource.CLOSED) {
      // Server stopped or network down: EventSource keeps retrying by itself.
      if (run.connected !== false) {
        runs.set(runId, { ...run, connected: false })
        notify()
      }
      return
    }
    // The stream was refused (e.g. 404 after a server restart): ask whether the run still exists.
    sources.delete(runId)
    void checkRun(runId)
  }
}

/** After the stream was refused: finished runs are replayed, unknown runs are marked failed. */
async function checkRun(runId: string) {
  let status = 0
  try {
    status = (await fetch(`/api/runs/${runId}`)).status
  } catch {
    /* server still down */
  }
  const run = runs.get(runId)
  if (!run || !isLive(run)) return
  if (status === 200) {
    // The run exists (e.g. finished and saved): follow it again to replay its events.
    dropRun(runId)
    followRun(runId)
    return
  }
  if (status === 0) {
    runs.set(runId, { ...run, connected: false })
    notify()
    setTimeout(() => void checkRun(runId), 3000)
    return
  }
  const failed: RunState = { ...run, status: 'failed', connected: true, pendingInput: null, error: INTERRUPTED }
  runs.set(runId, failed)
  notify()
  completionHandlers.forEach((h) => h(failed))
}

/** Called once for each run that reaches completed / failed. */
export function onRunFinished(handler: (run: RunState) => void) {
  completionHandlers.add(handler)
  return () => {
    completionHandlers.delete(handler)
  }
}

/** Forget a run so it is reloaded next time (e.g. after the server restarted). */
export function dropRun(runId: string) {
  sources.get(runId)?.close()
  sources.delete(runId)
  runs.delete(runId)
  seen.delete(runId)
  notify()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useRun(runId: string | null | undefined): RunState | undefined {
  return useSyncExternalStore(subscribe, () => (runId ? runs.get(runId) : undefined))
}
