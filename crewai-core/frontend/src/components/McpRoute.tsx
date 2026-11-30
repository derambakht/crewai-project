import { Bot, Check, ChevronLeft, Database, Loader2, Network, Plug, Server, Wrench, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { formatDuration } from '../lib/trace'
import type { McpCallSummary } from '../lib/types'
import { DataView, isStructured } from './DataView'
import { Collapsible, cx, JsonView } from './ui'

type CallLike = Partial<McpCallSummary> & Record<string, any>

function Hop({ icon, label, value, mono }: { icon: ReactNode; label: string; value: ReactNode; mono?: ReactNode }) {
  return (
    <div className="flex min-w-0 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-1 dark:border-slate-700 dark:bg-slate-900">
      <span className="text-slate-400">{icon}</span>
      <div className="min-w-0 leading-tight">
        <div className="text-[9.5px] text-slate-400">{label}</div>
        <div className="truncate text-[12px] font-semibold" dir="auto">
          {value}
        </div>
        {mono && (
          <div className="truncate font-mono text-[10px] text-slate-500" dir="ltr">
            {mono}
          </div>
        )}
      </div>
    </div>
  )
}

const Arrow = () => <ChevronLeft className="size-3.5 shrink-0 text-slate-300" />

/** Agent › MCP hub › service › tool: exactly which service answered a tool call. */
export function McpRoute({ call, agent }: { call: CallLike; agent?: string | null }) {
  return (
    <div className="flex flex-wrap items-center gap-1 rounded-xl bg-emerald-50/60 p-1.5 dark:bg-emerald-950/30">
      {(agent ?? call.agent) && (
        <>
          <Hop icon={<Bot className="size-3.5" />} label="Agent" value={agent ?? call.agent} />
          <Arrow />
        </>
      )}
      {call.hub ? (
        <>
          <Hop icon={<Network className="size-3.5" />} label="MCP hub" value={<span dir="ltr">{call.hub}</span>} />
          <Arrow />
          <Hop
            icon={<Server className="size-3.5" />}
            label="سرویس"
            value={call.service_title ?? call.service ?? '—'}
            mono={call.service_title ? call.service : undefined}
          />
        </>
      ) : (
        <Hop icon={<Server className="size-3.5" />} label="سرور MCP" value={<span dir="ltr">{call.server ?? '—'}</span>} />
      )}
      <Arrow />
      <Hop
        icon={<Wrench className="size-3.5" />}
        label="ابزار"
        value={call.tool_title ?? call.tool ?? '—'}
        mono={call.tool_title ? call.tool : undefined}
      />
    </div>
  )
}

function StatusDot({ status }: { status: McpCallSummary['status'] }) {
  if (status === 'running') return <Loader2 className="size-3 animate-spin text-indigo-500" />
  if (status === 'failed') return <X className="size-3 text-rose-500" />
  return <Check className="size-3 text-emerald-500" />
}

/** "Services used for this answer": one row per MCP tool call, grouped by service. */
export function McpCallsList({ calls }: { calls: McpCallSummary[] }) {
  if (!calls.length) return null
  const services = [...new Set(calls.map((c) => c.service_title ?? c.service ?? c.server ?? 'MCP'))]
  return (
    <Collapsible
      className="mt-3"
      title={
        <span className="flex flex-wrap items-center gap-1.5 text-[12.5px]">
          <Plug className="size-3.5 text-emerald-600" />
          سرویس‌ها و ابزارهای MCP فراخوانی‌شده
          <span className="font-normal text-slate-500">
            ({calls.length} فراخوانی · {services.join('، ')})
          </span>
        </span>
      }
    >
      <div className="space-y-1">
        {calls.map((c, i) => (
          <Collapsible
            key={c.id}
            title={
              <span className="flex min-w-0 flex-wrap items-center gap-1.5 text-[12px] font-normal">
                <span className="text-slate-400 tabular-nums">{i + 1}.</span>
                <StatusDot status={c.status} />
                <b className="font-semibold">{c.tool_title ?? c.tool}</b>
                <span className="font-mono text-[10.5px] text-slate-500" dir="ltr">
                  {c.hub ? `${c.hub} › ${c.service} › ${c.tool}` : `${c.server} › ${c.tool}`}
                </span>
              </span>
            }
            right={
              c.duration_ms ? (
                <span className="font-mono text-[10px] text-slate-400">{formatDuration(c.duration_ms)}</span>
              ) : undefined
            }
          >
            <div className="space-y-2">
              <McpRoute call={c} />
              <div className="text-[11px] font-semibold text-slate-500">آرگومان‌ها</div>
              <JsonView value={c.args ?? {}} />
              {c.result !== undefined && (
                <>
                  <div className="text-[11px] font-semibold text-slate-500">نتیجه</div>
                  <DataView value={c.result} />
                </>
              )}
              {c.error && (
                <div className={cx('rounded-lg bg-rose-50 p-2 font-mono text-[11px] text-rose-700', 'dark:bg-rose-950')} dir="ltr">
                  {c.error}
                </div>
              )}
            </div>
          </Collapsible>
        ))}
      </div>
    </Collapsible>
  )
}

/**
 * The data the agents received from the systems, as grids / detail cards.
 * One tab per MCP call; the last call (usually the most specific) is open.
 */
export function McpResultsPanel({ calls }: { calls: McpCallSummary[] }) {
  const withData = calls.filter((c) => c.status === 'done' && isStructured(c.result))
  const [picked, setPicked] = useState<string | null>(null)
  if (!withData.length) return null
  const active = withData.find((c) => c.id === picked) ?? withData.at(-1)!
  return (
    <div className="mt-3 space-y-2 rounded-xl border border-slate-200 bg-slate-50/60 p-2.5 dark:border-slate-800 dark:bg-slate-950/40">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="flex items-center gap-1.5 px-1 text-[12px] font-bold text-slate-600 dark:text-slate-300">
          <Database className="size-3.5 text-indigo-500" /> داده‌های دریافت‌شده از سیستم‌ها
        </span>
        <div className="flex-1" />
        {withData.length > 1 &&
          withData.map((c) => (
            <button
              key={c.id}
              onClick={() => setPicked(c.id)}
              className={cx(
                'rounded-full px-2.5 py-1 text-[11px] font-medium transition',
                c.id === active.id
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'bg-white text-slate-600 hover:bg-slate-100 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800',
              )}
            >
              {c.tool_title ?? c.tool}
            </button>
          ))}
      </div>
      <div className="flex flex-wrap items-center gap-1.5 px-1 text-[11px] text-slate-500">
        <Wrench className="size-3" />
        <b className="text-slate-700 dark:text-slate-200">{active.tool_title ?? active.tool}</b>
        <span className="font-mono text-[10.5px]" dir="ltr">
          {active.hub ? `${active.hub} › ${active.service}` : active.server}
        </span>
        {!!active.args && Object.keys(active.args as object).length > 0 && (
          <span className="font-mono text-[10.5px] text-slate-400" dir="ltr">
            {JSON.stringify(active.args)}
          </span>
        )}
      </div>
      <DataView key={active.id} value={active.result} />
    </div>
  )
}
