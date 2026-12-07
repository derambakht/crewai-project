import { Activity, Brain, Clock, Coins, Database, GitFork, ListTree, Maximize2, Minimize2, Plug, Radio, Users, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useRun } from '../lib/runStore'
import { buildTree, currentStep, flowView, formatDuration, graphMaps, runStats, type Step } from '../lib/trace'
import type { FlowGraph } from '../lib/types'
import { FlowDiagram, FlowLegend } from './FlowDiagram'
import { StepDetails, Timeline } from './Timeline'
import { Badge, cx, EmptyHint, IconButton, JsonView } from './ui'

type Tab = 'flow' | 'timeline' | 'state' | 'events'

const TABS: { key: Tab; label: string; icon: typeof GitFork }[] = [
  { key: 'flow', label: 'نمودار جریان', icon: GitFork },
  { key: 'timeline', label: 'مراحل اجرا', icon: ListTree },
  { key: 'state', label: 'State', icon: Database },
  { key: 'events', label: 'رویدادها', icon: Radio },
]

export function TracePanel({
  runId,
  graph,
  onClose,
  fullscreen = false,
  onToggleFullscreen,
}: {
  runId: string | null
  graph?: FlowGraph
  onClose?: () => void
  /** the panel covers the whole window: diagram and details side by side */
  fullscreen?: boolean
  onToggleFullscreen?: () => void
}) {
  const run = useRun(runId)
  const [tab, setTab] = useState<Tab>('flow')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [selectedMethod, setSelectedMethod] = useState<string | null>(null)

  useEffect(() => {
    setSelectedId(null)
    setSelectedMethod(null)
  }, [runId])

  const maps = useMemo(() => graphMaps(graph), [graph])
  const tree = useMemo(() => buildTree(run?.events ?? [], maps.labels, maps.crews), [run?.events, maps])
  const view = useMemo(() => flowView(tree, graph), [tree, graph])
  const stats = useMemo(() => runStats(tree), [tree])
  const live = run?.status === 'running' || run?.status === 'waiting_input' || run?.status === 'connecting'
  const active = currentStep(tree)

  // Follow the running method unless the user picked one.
  const activeMethod = active.find((s) => s.kind === 'method')?.data.method as string | undefined
  const lastMethod = [...tree.byId.values()].filter((s) => s.kind === 'method').at(-1)?.data.method as string | undefined
  const focusMethod = selectedMethod ?? activeMethod ?? lastMethod ?? null
  const methodStep = focusMethod ? view.methods[focusMethod]?.step : undefined
  const selected = selectedId ? tree.byId.get(selectedId) : undefined

  const select = (s: Step) => setSelectedId(s.id)

  // Esc leaves full screen
  useEffect(() => {
    if (!fullscreen || !onToggleFullscreen) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onToggleFullscreen()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [fullscreen, onToggleFullscreen])

  return (
    <aside className="flex h-full min-h-0 flex-col bg-white dark:bg-slate-900">
      {/* header */}
      <div className="flex items-center gap-2 border-b border-slate-200 px-4 py-2.5 dark:border-slate-800">
        <Activity className="size-4 text-indigo-500" />
        <h2 className="text-sm font-bold">پشت صحنه درخواست</h2>
        {run && <RunStatusBadge status={run.status} />}
        <div className="flex-1" />
        {onToggleFullscreen && (
          <IconButton
            title={fullscreen ? 'خروج از تمام‌صفحه (Esc)' : 'تمام‌صفحه'}
            // below lg the panel already covers the screen
            className={fullscreen ? undefined : 'hidden lg:inline-flex'}
            onClick={onToggleFullscreen}
          >
            {fullscreen ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
          </IconButton>
        )}
        {onClose && (
          <IconButton title="بستن" onClick={onClose}>
            <X className="size-4" />
          </IconButton>
        )}
      </div>

      {run && (
        <div className="flex flex-wrap gap-1.5 border-b border-slate-200 px-4 py-2 dark:border-slate-800">
          <Stat icon={Clock} label="زمان" value={formatDuration(live ? Date.now() - (run.startedAt ?? 0) * 1000 : stats.durationMs)} />
          <Stat icon={Users} label="Agent" value={stats.agents} />
          <Stat icon={Brain} label="LLM" value={stats.llmCalls} />
          {stats.tokens > 0 && <Stat icon={Coins} label="توکن" value={stats.tokens.toLocaleString('fa-IR')} />}
          <Stat icon={Plug} label="MCP" value={stats.mcpCalls} />
          {stats.knowledge > 0 && <Stat icon={Database} label="RAG" value={stats.knowledge} />}
        </div>
      )}

      {/* tabs */}
      <div className="flex gap-1 border-b border-slate-200 px-3 dark:border-slate-800">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={cx(
              'flex items-center gap-1.5 border-b-2 px-2.5 py-2 text-xs font-medium transition-colors',
              tab === t.key
                ? 'border-indigo-500 text-indigo-600 dark:text-indigo-400'
                : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200',
            )}
          >
            <t.icon className="size-3.5" />
            {t.label}
          </button>
        ))}
      </div>

      <div className="min-h-0 flex-1">
        {tab === 'flow' && (
          <div className="flex h-full flex-col">
            <div className="border-b border-slate-100 px-3 py-1.5 dark:border-slate-800">
              <FlowLegend />
            </div>
            <div className={cx('flex min-h-0 flex-1', fullscreen ? 'flex-col lg:flex-row' : 'flex-col')}>
              <div className="relative min-h-0 flex-3">
                {graph ? (
                  <FlowDiagram
                    graph={graph}
                    view={run ? view : undefined}
                    selectedMethod={focusMethod}
                    onSelectMethod={(m) => {
                      setSelectedMethod(m)
                      setSelectedId(view.methods[m]?.step?.id ?? null)
                    }}
                  />
                ) : (
                  <EmptyHint>در حال بارگذاری نمودار…</EmptyHint>
                )}
              </div>
              <div
                className={cx(
                  'min-h-0 overflow-y-auto border-slate-200 p-3 dark:border-slate-800',
                  fullscreen ? 'flex-2 border-t lg:w-[min(560px,38%)] lg:flex-none lg:border-t-0 lg:border-s' : 'flex-2 border-t',
                )}
              >
                {!run ? (
                  <EmptyHint icon={<GitFork className="size-6" />}>
                    این نمودار مستقیماً از ساختار SupportFlow در CrewAI ساخته شده است.
                    <br />
                    پیامی بفرستید تا مسیر پردازش آن را به‌صورت زنده ببینید.
                  </EmptyHint>
                ) : selected && selected.kind !== 'method' ? (
                  <div className="space-y-3">
                    <button className="text-xs text-indigo-600 hover:underline" onClick={() => setSelectedId(null)}>
                      → بازگشت به مراحل «{methodStep?.title}»
                    </button>
                    <StepDetails step={selected} graph={graph} />
                  </div>
                ) : methodStep ? (
                  <div className="space-y-2">
                    <StepDetails step={methodStep} graph={graph} />
                    {methodStep.children.length > 0 && (
                      <div className="rounded-lg border border-slate-200 p-1.5 dark:border-slate-800">
                        <Timeline roots={methodStep.children} selectedId={selectedId} onSelect={select} live={live} />
                      </div>
                    )}
                  </div>
                ) : (
                  <EmptyHint>روی یک مرحله در نمودار کلیک کنید.</EmptyHint>
                )}
              </div>
            </div>
          </div>
        )}

        {tab === 'timeline' && (
          <div className={cx('flex h-full', fullscreen ? 'flex-col lg:flex-row' : 'flex-col')}>
            <div className="min-h-0 flex-1 overflow-y-auto p-2">
              {tree.roots.length ? (
                <Timeline roots={tree.roots} selectedId={selectedId} onSelect={select} live={live} />
              ) : (
                <EmptyHint icon={<ListTree className="size-6" />}>هنوز مرحله‌ای ثبت نشده است.</EmptyHint>
              )}
            </div>
            {selected && (
              <div
                className={cx(
                  'overflow-y-auto border-slate-200 p-3 dark:border-slate-800',
                  fullscreen
                    ? 'max-h-[55%] border-t lg:max-h-none lg:w-[min(640px,45%)] lg:border-t-0 lg:border-s'
                    : 'max-h-[55%] border-t',
                )}
              >
                <StepDetails step={selected} graph={graph} />
              </div>
            )}
          </div>
        )}

        {tab === 'state' && (
          <div className="h-full overflow-y-auto p-3">
            {run?.state ? (
              <JsonView value={run.state} maxHeight="max-h-none" />
            ) : (
              (() => {
                const lastState = [...tree.byId.values()].filter((s) => s.kind === 'method' && s.endData?.state).at(-1)
                return lastState ? (
                  <JsonView value={lastState.endData!.state} maxHeight="max-h-none" />
                ) : (
                  <EmptyHint icon={<Database className="size-6" />}>State در پایان هر مرحله Flow اینجا نمایش داده می‌شود.</EmptyHint>
                )
              })()
            )}
          </div>
        )}

        {tab === 'events' && (
          <div className="h-full overflow-y-auto p-2 font-mono text-[11px]">
            {tree.sorted.length ? (
              tree.sorted.map((ev) => (
                <details key={ev.id} className="border-b border-slate-100 py-1 dark:border-slate-800">
                  <summary className="cursor-pointer" dir="ltr">
                    <span className="text-slate-400">{new Date(ev.ts * 1000).toLocaleTimeString('en-GB')}</span>{' '}
                    <span className="text-indigo-600 dark:text-indigo-400">{ev.type}</span>{' '}
                    <span className="text-slate-500">
                      {ev.data.method ?? ev.data.crew ?? ev.data.tool ?? ev.data.task ?? ev.data.agent ?? ''}
                    </span>
                  </summary>
                  <JsonView value={ev} />
                </details>
              ))
            ) : (
              <EmptyHint icon={<Radio className="size-6" />}>رویدادهای Event Bus در CrewAI اینجا نمایش داده می‌شوند.</EmptyHint>
            )}
          </div>
        )}
      </div>
    </aside>
  )
}

function Stat({ icon: Icon, label, value }: { icon: typeof Clock; label: string; value: string | number | undefined }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-1 text-[11px] dark:bg-slate-800">
      <Icon className="size-3 text-slate-400" />
      <span className="text-slate-500">{label}</span>
      <b className="tabular-nums">{value ?? '—'}</b>
    </span>
  )
}

export function RunStatusBadge({ status }: { status: string }) {
  switch (status) {
    case 'connecting':
    case 'running':
      return <Badge tone="indigo">در حال اجرا</Badge>
    case 'waiting_input':
      return <Badge tone="pink">منتظر ورودی</Badge>
    case 'completed':
      return <Badge tone="emerald">تکمیل شد</Badge>
    case 'failed':
      return <Badge tone="rose">خطا</Badge>
    default:
      return null
  }
}
