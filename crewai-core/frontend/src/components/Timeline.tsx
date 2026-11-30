import {
  BookOpen,
  Bot,
  Brain,
  Check,
  ChevronDown,
  ClipboardList,
  Flag,
  GitFork,
  Hourglass,
  Loader2,
  Plug,
  PlugZap,
  ShieldCheck,
  Users,
  Workflow,
  Wrench,
  X,
  type LucideIcon,
} from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { formatDuration, KIND_LABEL, ragCallerLabel, type Step, type StepKind, type StepStatus } from '../lib/trace'
import { DataView } from './DataView'
import { GuardrailStepDetails } from './Guardrails'
import { McpRoute } from './McpRoute'
import { MODE_TITLE, RagPipeline, RagResultList } from './RagResults'
import type { FlowGraph } from '../lib/types'
import { Badge, Collapsible, cx, JsonView } from './ui'

export const KIND_STYLE: Record<StepKind, { icon: LucideIcon; color: string }> = {
  flow: { icon: Workflow, color: 'text-indigo-600 bg-indigo-50 dark:bg-indigo-950 dark:text-indigo-300' },
  method: { icon: GitFork, color: 'text-violet-600 bg-violet-50 dark:bg-violet-950 dark:text-violet-300' },
  crew: { icon: Users, color: 'text-sky-600 bg-sky-50 dark:bg-sky-950 dark:text-sky-300' },
  task: { icon: ClipboardList, color: 'text-cyan-700 bg-cyan-50 dark:bg-cyan-950 dark:text-cyan-300' },
  agent: { icon: Bot, color: 'text-amber-700 bg-amber-50 dark:bg-amber-950 dark:text-amber-300' },
  llm: { icon: Brain, color: 'text-fuchsia-600 bg-fuchsia-50 dark:bg-fuchsia-950 dark:text-fuchsia-300' },
  tool: { icon: Wrench, color: 'text-slate-600 bg-slate-100 dark:bg-slate-800 dark:text-slate-300' },
  mcp_tool: { icon: Plug, color: 'text-emerald-700 bg-emerald-50 dark:bg-emerald-950 dark:text-emerald-300' },
  mcp_connect: { icon: PlugZap, color: 'text-emerald-700 bg-emerald-50 dark:bg-emerald-950 dark:text-emerald-300' },
  knowledge: { icon: BookOpen, color: 'text-teal-700 bg-teal-50 dark:bg-teal-950 dark:text-teal-300' },
  input: { icon: Hourglass, color: 'text-pink-600 bg-pink-50 dark:bg-pink-950 dark:text-pink-300' },
  guardrail: { icon: ShieldCheck, color: 'text-indigo-700 bg-indigo-50 dark:bg-indigo-950 dark:text-indigo-300' },
  lifecycle: { icon: Flag, color: 'text-slate-600 bg-slate-100 dark:bg-slate-800 dark:text-slate-300' },
}

export function StepStatusIcon({ status }: { status: StepStatus }) {
  if (status === 'running') return <Loader2 className="size-3.5 animate-spin text-indigo-500" />
  if (status === 'done') return <Check className="size-3.5 text-emerald-500" />
  if (status === 'failed') return <X className="size-3.5 text-rose-500" />
  if (status === 'waiting') return <Hourglass className="size-3.5 animate-pulse text-pink-500" />
  return null
}

function StepRow({
  step,
  depth,
  selectedId,
  onSelect,
  now,
}: {
  step: Step
  depth: number
  selectedId: string | null
  onSelect: (s: Step) => void
  now: number
}) {
  // Expand the interesting levels by default; LLM internals stay folded.
  // Agents are opened when they called tools, so every MCP call is visible.
  const usedTools = step.kind === 'agent' && step.children.some((c) => c.kind === 'tool' || c.kind === 'mcp_tool')
  const [open, setOpen] = useState(
    step.kind !== 'llm' && step.kind !== 'agent' ? true : usedTools || step.status === 'running',
  )
  const style = KIND_STYLE[step.kind]
  const Icon = style.icon
  const end = step.endTs ?? (step.status === 'running' || step.status === 'waiting' ? now : step.startTs)
  const duration = (end - step.startTs) * 1000
  const ref = useRef<HTMLDivElement>(null)
  const selected = selectedId === step.id

  useEffect(() => {
    if (selected) ref.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [selected])

  return (
    <div className="animate-fade-in">
      <div
        ref={ref}
        onClick={() => onSelect(step)}
        style={{ paddingInlineStart: depth * 18 + 4 }}
        className={cx(
          'group flex cursor-pointer items-center gap-1.5 rounded-md py-1 pe-2 text-[12.5px] transition-colors',
          selected ? 'bg-indigo-50 dark:bg-indigo-950/60' : 'hover:bg-slate-100 dark:hover:bg-slate-800/60',
        )}
      >
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation()
            setOpen((o) => !o)
          }}
          className={cx('size-4 shrink-0 text-slate-400', !step.children.length && 'invisible')}
        >
          <ChevronDown className={cx('size-4 transition-transform', !open && '-rotate-90 rtl:rotate-90')} />
        </button>
        <span className={cx('flex size-5 shrink-0 items-center justify-center rounded', style.color)}>
          <Icon className="size-3" />
        </span>
        <span className="flex min-w-0 flex-1 items-baseline gap-2">
          <span className="truncate font-medium" dir="auto">
            {step.title}
          </span>
          {step.subtitle && (
            <span className="min-w-0 truncate text-[11px] text-slate-400" dir="auto">
              {step.subtitle}
            </span>
          )}
        </span>
        {step.kind !== 'lifecycle' && step.status !== 'info' && (
          <span className="shrink-0 font-mono text-[10px] text-slate-400 tabular-nums">{formatDuration(duration)}</span>
        )}
        <StepStatusIcon status={step.status} />
      </div>
      {open && step.children.length > 0 && (
        <div className="relative">
          {/* indentation guide */}
          <span
            className="absolute inset-y-0 w-px bg-slate-200 dark:bg-slate-800"
            style={{ insetInlineStart: depth * 18 + 12 }}
          />
          {step.children.map((c) => (
            <StepRow key={c.id} step={c} depth={depth + 1} selectedId={selectedId} onSelect={onSelect} now={now} />
          ))}
        </div>
      )}
    </div>
  )
}

export function Timeline({
  roots,
  selectedId,
  onSelect,
  live,
}: {
  roots: Step[]
  selectedId: string | null
  onSelect: (s: Step) => void
  live: boolean
}) {
  const [now, setNow] = useState(Date.now() / 1000)
  useEffect(() => {
    if (!live) return
    const t = setInterval(() => setNow(Date.now() / 1000), 250)
    return () => clearInterval(t)
  }, [live])
  return (
    <div className="space-y-px">
      {roots.map((s) => (
        <StepRow key={s.id} step={s} depth={0} selectedId={selectedId} onSelect={onSelect} now={now} />
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ details

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-1">
      <div className="text-[11px] font-semibold text-slate-500">{label}</div>
      {children}
    </div>
  )
}

function Text({ children }: { children: unknown }) {
  if (children === null || children === undefined || children === '') return <span className="text-xs text-slate-400">—</span>
  if (typeof children === 'object') return <JsonView value={children} />
  return (
    <div
      dir="auto"
      className="max-h-60 overflow-auto rounded-lg bg-slate-50 p-2.5 text-[12.5px] leading-6 whitespace-pre-wrap dark:bg-slate-800/60"
    >
      {String(children)}
    </div>
  )
}

const ROLE_TONE: Record<string, 'indigo' | 'emerald' | 'amber' | 'slate'> = {
  system: 'slate',
  user: 'indigo',
  assistant: 'emerald',
  tool: 'amber',
}

export function StepDetails({ step, graph }: { step: Step; graph?: FlowGraph }) {
  const d = step.data
  const e = step.endData ?? {}
  const duration = step.endTs ? (step.endTs - step.startTs) * 1000 : undefined
  const node = step.kind === 'method' ? graph?.nodes.find((n) => n.id === d.method) : undefined

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="indigo">{KIND_LABEL[step.kind]}</Badge>
        <span className="font-bold" dir="auto">
          {step.title}
        </span>
        <StepStatusIcon status={step.status} />
        {duration !== undefined && <span className="font-mono text-[11px] text-slate-400">{formatDuration(duration)}</span>}
      </div>

      {step.kind === 'method' && (
        <>
          {node?.description && <p className="text-sm text-slate-600 dark:text-slate-300">{node.description}</p>}
          {node?.crew && (
            <div className="flex flex-wrap gap-1">
              <Badge tone="sky">{node.crew}</Badge>
              {node.agents?.map((a) => (
                <Badge key={a}>{a}</Badge>
              ))}
            </div>
          )}
          {node?.mcp && (
            <Field label="سرویس‌های MCP این مرحله">
              <div className="flex flex-wrap gap-1">
                {node.mcp.map((m) => (
                  <Badge key={m} tone="emerald">
                    <span dir="ltr">{m}</span>
                  </Badge>
                ))}
                {node.mcp_tools?.map((t) => (
                  <Badge key={t}>
                    <span dir="ltr" className="font-mono">
                      {t}
                    </span>
                  </Badge>
                ))}
              </div>
            </Field>
          )}
          {e.result !== undefined && e.result !== null && (
            <Field label={node?.is_router ? 'مسیر انتخاب‌شده (router)' : 'خروجی متد'}>
              <Text>{e.result}</Text>
            </Field>
          )}
          {e.state && (
            <Collapsible title="وضعیت Flow پس از این مرحله (state)">
              <JsonView value={e.state} />
            </Collapsible>
          )}
        </>
      )}

      {step.kind === 'crew' && (
        <>
          {e.total_tokens ? <Badge tone="sky">{e.total_tokens} توکن</Badge> : null}
          <Field label="خروجی Crew">
            <Text>{e.output ?? e.error}</Text>
          </Field>
        </>
      )}

      {step.kind === 'task' && (
        <>
          <Field label="Agent مسئول">
            <Text>{d.agent}</Text>
          </Field>
          <Collapsible title="شرح Task (پرامپت)">
            <Text>{d.description}</Text>
          </Collapsible>
          <Collapsible title="خروجی مورد انتظار">
            <Text>{d.expected_output}</Text>
          </Collapsible>
          <Field label="خروجی Task">
            <Text>{e.output ?? e.error}</Text>
          </Field>
        </>
      )}

      {step.kind === 'agent' && (
        <>
          {d.goal && (
            <Field label="هدف Agent">
              <Text>{d.goal}</Text>
            </Field>
          )}
          <Field label="ابزارها">
            <div className="flex flex-wrap gap-1">
              {(d.tools ?? []).length ? d.tools.map((t: string) => <Badge key={t}>{t}</Badge>) : <span className="text-xs text-slate-400">بدون ابزار</span>}
            </div>
          </Field>
          <Field label="خروجی Agent">
            <Text>{e.output ?? e.error}</Text>
          </Field>
        </>
      )}

      {step.kind === 'llm' && (
        <>
          <div className="flex flex-wrap gap-1">
            <Badge tone="pink">{d.model}</Badge>
            {e.usage?.total_tokens && <Badge>{e.usage.total_tokens} توکن</Badge>}
            {e.usage?.prompt_tokens && <Badge>ورودی {e.usage.prompt_tokens}</Badge>}
            {e.usage?.completion_tokens && <Badge>خروجی {e.usage.completion_tokens}</Badge>}
          </div>
          {d.tools?.length > 0 && (
            <Field label="ابزارهای در دسترس مدل">
              <div className="flex flex-wrap gap-1">
                {d.tools.map((t: string) => (
                  <Badge key={t} tone="emerald">
                    {t}
                  </Badge>
                ))}
              </div>
            </Field>
          )}
          <Field label="پیام‌های ارسالی به مدل">
            <div className="space-y-1.5">
              {(d.messages ?? []).map((m: { role: string; content: string }, i: number) => (
                <Collapsible
                  key={i}
                  defaultOpen={i === (d.messages?.length ?? 0) - 1}
                  title={<Badge tone={ROLE_TONE[m.role] ?? 'slate'}>{m.role}</Badge>}
                  right={<span className="max-w-48 truncate text-[11px] font-normal text-slate-400">{m.content.slice(0, 60)}</span>}
                >
                  <Text>{m.content}</Text>
                </Collapsible>
              ))}
            </div>
          </Field>
          <Field label="پاسخ مدل">
            <Text>{e.response ?? e.error}</Text>
          </Field>
        </>
      )}

      {(step.kind === 'tool' || step.kind === 'mcp_tool') && (
        <>
          {step.kind === 'mcp_tool' && (
            <>
              <McpRoute call={d} agent={step.events[0]?.agent ?? step.agent} />
              <div className="flex flex-wrap gap-1">
                {d.transport && <Badge>{d.transport}</Badge>}
                {d.url && (
                  <Badge>
                    <span dir="ltr">{d.url}</span>
                  </Badge>
                )}
                {e.duration_ms && <Badge>{Math.round(e.duration_ms)}ms</Badge>}
              </div>
            </>
          )}
          {step.kind === 'tool' && d.mcp && (
            <>
              <McpRoute call={d.mcp} agent={step.events[0]?.agent ?? step.agent} />
              <p className="text-[11px] text-slate-500">
                نام ابزار در Agent: <span className="font-mono" dir="ltr">{d.tool}</span>
              </p>
            </>
          )}
          <Field label="آرگومان‌ها">
            <JsonView value={d.args} />
          </Field>
          <Field label={e.error ? 'خطا' : 'نتیجه'}>
            {e.error ? <JsonView value={e.error} /> : <DataView value={e.output ?? e.result ?? '—'} />}
          </Field>
        </>
      )}

      {step.kind === 'mcp_connect' && (
        <div className="flex flex-wrap gap-1">
          <Badge tone="emerald">{d.hub ?? d.server}</Badge>
          <Badge>{d.transport}</Badge>
          {d.url && <Badge>{d.url}</Badge>}
          {e.duration_ms && <Badge>{Math.round(e.duration_ms)}ms</Badge>}
          {e.error && <Text>{e.error}</Text>}
        </div>
      )}

      {step.kind === 'knowledge' && step.events[0]?.type === 'rag_search_started' && (
        <>
          <Field label="پرسش جستجو">
            <Text>{d.query}</Text>
          </Field>
          <div className="flex flex-wrap gap-1">
            <Badge tone="violet">{MODE_TITLE[d.mode] ?? d.mode}</Badge>
            {d.caller && <Badge>{ragCallerLabel(d.caller)}</Badge>}
            {d.domains?.length ? <Badge>دامنه: {d.domains.join('، ')}</Badge> : null}
          </div>
          {e.error && (
            <Field label="خطا">
              <Text>{e.error}</Text>
            </Field>
          )}
          {e.results && (
            <Field label={`گزیده‌های نهایی (${e.results.length})`}>
              <RagResultList results={e.results} />
            </Field>
          )}
          {e.diagnostics && (
            <Collapsible title="مراحل پایپ‌لاین RAG" defaultOpen>
              <RagPipeline d={e.diagnostics} />
            </Collapsible>
          )}
          {step.status === 'running' && <p className="text-xs text-slate-500">در حال جستجو…</p>}
        </>
      )}

      {step.kind === 'knowledge' && step.events[0]?.type !== 'rag_search_started' && (
        <>
          <Field label="پرسش جستجو">
            <Text>{e.query ?? d.query}</Text>
          </Field>
          <Field label="متن بازیابی‌شده">
            <Text>{e.retrieved ?? e.error}</Text>
          </Field>
        </>
      )}

      {step.kind === 'input' && (
        <>
          <Field label="درخواست">
            <Text>{d.question}</Text>
          </Field>
          {d.assessment && (
            <Collapsible title="ارزیابی AI">
              <JsonView value={d.assessment} />
            </Collapsible>
          )}
          <Field label="پاسخ">
            <JsonView value={step.endData ?? 'در انتظار…'} />
          </Field>
        </>
      )}

      {step.kind === 'guardrail' && <GuardrailStepDetails data={d} />}

      {(step.kind === 'flow' || step.kind === 'lifecycle') && <JsonView value={{ ...d, ...e }} />}

      <Collapsible title="رویدادهای خام CrewAI">
        <JsonView value={step.events} maxHeight="max-h-96" />
      </Collapsible>
    </div>
  )
}
