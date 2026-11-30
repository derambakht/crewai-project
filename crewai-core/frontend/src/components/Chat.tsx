import {
  AlertTriangle,
  ArrowUp,
  Bot,
  ChevronLeft,
  Gavel,
  IdCard,
  Plug,
  RotateCcw,
  Sparkles,
  User,
  Workflow,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api } from '../lib/api'
import { followRun, useRun } from '../lib/runStore'
import { buildTree, currentStep, knowledgeFromEvents, mcpCallsFromEvents, type Step } from '../lib/trace'
import type { InputRequest, Message, Sample } from '../lib/types'
import { GuardrailSummary } from './Guardrails'
import { McpCallsList, McpResultsPanel } from './McpRoute'
import { KnowledgeSources } from './RagResults'
import { McpResultView } from './McpToolRunner'
import { KIND_STYLE } from './Timeline'
import { Badge, Button, Collapsible, CopyButton, cx, inputClass, Markdown, Spinner, type Tone } from './ui'

const CATEGORY: Record<string, { label: string; tone: Tone }> = {
  technical: { label: 'فنی', tone: 'sky' },
  complaint: { label: 'شکایت', tone: 'amber' },
  finance: { label: 'مالی', tone: 'emerald' },
  hr: { label: 'منابع انسانی', tone: 'violet' },
}

// ------------------------------------------------------------------ messages

export function MessageList({
  messages,
  methodLabels,
  selectedRunId,
  onShowTrace,
  onRetry,
}: {
  messages: Message[]
  methodLabels: Record<string, string>
  selectedRunId: string | null
  onShowTrace: (runId: string) => void
  onRetry: (text: string) => void
}) {
  const bottom = useRef<HTMLDivElement>(null)
  const last = messages.at(-1)
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages.length, last?.content, last?.status])

  return (
    <div className="mx-auto w-full max-w-3xl space-y-6 px-4 py-6">
      {messages.map((m, i) =>
        m.role === 'user' ? (
          <UserBubble key={m.id} message={m} />
        ) : m.role === 'tool' ? (
          <ToolBubble key={m.id} message={m} />
        ) : (
          <AssistantBubble
            key={m.id}
            message={m}
            methodLabels={methodLabels}
            selected={!!m.run_id && m.run_id === selectedRunId}
            onShowTrace={onShowTrace}
            onRetry={() => {
              const question = messages.slice(0, i).reverse().find((x) => x.role === 'user')
              if (question) onRetry(question.content)
            }}
          />
        ),
      )}
      <div ref={bottom} />
    </div>
  )
}

function Avatar({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx('flex size-8 shrink-0 items-center justify-center rounded-full', className)}>{children}</div>
}

function UserBubble({ message }: { message: Message }) {
  return (
    <div className="flex animate-fade-in items-start justify-start gap-3">
      <Avatar className="bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
        <User className="size-4" />
      </Avatar>
      <div
        dir="auto"
        className="max-w-[85%] rounded-2xl rounded-ss-sm bg-indigo-600 px-4 py-2.5 text-[15px] leading-8 whitespace-pre-wrap text-white shadow-sm"
      >
        {message.content}
      </div>
    </div>
  )
}

function ToolBubble({ message }: { message: Message }) {
  const call = message.tool_call
  if (!call) return null
  return (
    <div className="flex animate-fade-in items-start gap-3">
      <Avatar className="bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
        <Plug className="size-4" />
      </Avatar>
      <div className="min-w-0 flex-1">
        <Collapsible
          defaultOpen
          title={
            <span className="flex items-center gap-2">
              فراخوانی مستقیم MCP
              {call.tool_title && <span className="font-normal">{call.tool_title}</span>}
              <span className="font-mono text-[11px] font-normal text-slate-500" dir="ltr">
                {call.hub ? `${call.hub} › ${call.service} › ${call.tool.split('__').at(-1)}` : `${call.server} › ${call.tool}`}
              </span>
            </span>
          }
          right={<Badge tone={call.is_error ? 'rose' : 'emerald'}>{call.is_error ? 'خطا' : 'موفق'}</Badge>}
        >
          <McpResultView result={call} />
        </Collapsible>
      </div>
    </div>
  )
}

function AssistantBubble({
  message,
  methodLabels,
  selected,
  onShowTrace,
  onRetry,
}: {
  message: Message
  methodLabels: Record<string, string>
  selected: boolean
  onShowTrace: (runId: string) => void
  onRetry: () => void
}) {
  const live = message.status === 'running' || message.status === 'waiting_input'
  useEffect(() => {
    if (live && message.run_id) followRun(message.run_id)
  }, [live, message.run_id])
  const run = useRun(message.run_id)

  const status = run && run.status !== 'connecting' ? run.status : message.status
  const content = message.content || run?.finalResponse || ''
  const error = message.error || run?.error
  const category = message.category ?? run?.state?.classification?.category
  const handledBy = message.handled_by || run?.handledBy
  const liveCalls = useMemo(() => (run ? mcpCallsFromEvents(run.events) : []), [run])
  const calls = message.mcp_calls ?? liveCalls
  const liveKnowledge = useMemo(() => (run ? knowledgeFromEvents(run.events) : []), [run])
  const knowledge = message.knowledge ?? liveKnowledge
  const guardrails = message.guardrails ?? run?.guardrails

  return (
    <div className="flex animate-fade-in items-start gap-3">
      <Avatar className="bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-sm">
        <Bot className="size-4" />
      </Avatar>
      <div
        className={cx(
          'min-w-0 flex-1 rounded-2xl rounded-se-sm border bg-white px-4 py-3 shadow-sm dark:bg-slate-900',
          selected ? 'border-indigo-300 dark:border-indigo-700' : 'border-slate-200 dark:border-slate-800',
        )}
      >
        {(status === 'running' || status === 'waiting_input') && run?.connected === false && (
          <div className="mb-2 flex items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950 dark:text-amber-300">
            <AlertTriangle className="size-3.5 shrink-0" />
            ارتباط با سرور قطع شده است؛ در حال تلاش برای اتصال دوباره…
          </div>
        )}
        {(status === 'running' || status === 'waiting_input') && run && (
          <LiveProgress events={run.events} methodLabels={methodLabels} />
        )}
        {(status === 'running' || status === 'waiting_input') && !run && (
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <Spinner /> در حال اتصال…
          </div>
        )}

        {run?.pendingInput && message.run_id && <InputRequestCard runId={message.run_id} request={run.pendingInput} />}

        {status === 'failed' && (
          <div className="space-y-2">
            <div className="flex items-start gap-2 text-sm text-rose-600 dark:text-rose-400">
              <AlertTriangle className="mt-1 size-4 shrink-0" />
              <div>
                <div className="font-semibold">پردازش پیام با خطا متوقف شد.</div>
                <div className="mt-1 font-mono text-xs break-all text-rose-500/90" dir="ltr">
                  {error}
                </div>
              </div>
            </div>
            <Button size="sm" onClick={onRetry}>
              <RotateCcw className="size-3.5" /> تلاش دوباره
            </Button>
          </div>
        )}

        {status === 'completed' && content && <Markdown>{content}</Markdown>}

        {knowledge.length > 0 && (
          <div className="mt-2">
            <KnowledgeSources searches={knowledge} />
          </div>
        )}
        <McpResultsPanel calls={calls} />
        <McpCallsList calls={calls} />
        {status !== 'running' && status !== 'waiting_input' && <GuardrailSummary report={guardrails} />}

        <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2 dark:border-slate-800">
          {category && CATEGORY[category] && <Badge tone={CATEGORY[category].tone}>{CATEGORY[category].label}</Badge>}
          {handledBy && (
            <Badge>
              <span dir="ltr" className="font-mono">
                {handledBy}
              </span>
            </Badge>
          )}
          <div className="flex-1" />
          {message.run_id && (
            <Button size="sm" variant="ghost" onClick={() => onShowTrace(message.run_id!)}>
              <Workflow className="size-3.5" /> پشت صحنه
            </Button>
          )}
          {content && status === 'completed' && <CopyButton text={content} />}
        </div>
      </div>
    </div>
  )
}

/** What the crews are doing right now, e.g. "تیم مالی › Finance Analyst › get_student_installments". */
function LiveProgress({ events, methodLabels }: { events: import('../lib/types').TraceEvent[]; methodLabels: Record<string, string> }) {
  const tree = useMemo(() => buildTree(events, methodLabels), [events, methodLabels])
  const path = currentStep(tree).filter((s) => s.kind !== 'flow')
  const methods = [...tree.byId.values()].filter((s) => s.kind === 'method')
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-1">
        {methods.map((m) => (
          <span
            key={m.id}
            className={cx(
              'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px]',
              m.status === 'done' && 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300',
              m.status === 'running' && 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300',
              m.status === 'failed' && 'bg-rose-50 text-rose-700',
            )}
          >
            {m.status === 'running' ? <Spinner className="size-3" /> : m.status === 'done' ? '✓' : '✗'} {m.title}
          </span>
        ))}
      </div>
      <div className="flex min-h-6 flex-wrap items-center gap-1 text-xs text-slate-500">
        <Sparkles className="size-3.5 animate-pulse text-indigo-500" />
        {path.length === 0 && <span>در حال آماده‌سازی…</span>}
        {path.map((s: Step, i) => {
          const Icon = KIND_STYLE[s.kind].icon
          return (
            <span key={s.id} className="inline-flex items-center gap-1">
              {i > 0 && <ChevronLeft className="size-3 text-slate-300" />}
              <Icon className="size-3" />
              <span dir="auto" className="max-w-56 truncate">
                {s.title}
              </span>
            </span>
          )
        })}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ human-in-the-loop

function InputRequestCard({ runId, request }: { runId: string; request: InputRequest }) {
  const [studentId, setStudentId] = useState('')
  const [reviewer, setReviewer] = useState('')
  const [notes, setNotes] = useState('')
  const [sending, setSending] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const send = async (answer: Record<string, unknown>, key: string) => {
    setSending(key)
    setError(null)
    try {
      await api.answerInput(runId, { request_id: request.request_id, ...answer })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSending(null)
    }
  }

  if (request.kind === 'student_id') {
    return (
      <form
        className="mt-3 space-y-2 rounded-xl border border-pink-200 bg-pink-50/60 p-3 dark:border-pink-900 dark:bg-pink-950/30"
        onSubmit={(e) => {
          e.preventDefault()
          send({ student_id: studentId }, 'id')
        }}
      >
        <div className="flex items-center gap-2 text-sm font-semibold text-pink-700 dark:text-pink-300">
          <IdCard className="size-4" /> {request.question}
          <Badge tone="pink">
            تلاش {request.attempt} از {request.max_attempts}
          </Badge>
        </div>
        <div className="flex gap-2">
          <input
            autoFocus
            dir="ltr"
            inputMode="numeric"
            className={inputClass}
            placeholder="مثلاً 2"
            value={studentId}
            onChange={(e) => setStudentId(e.target.value)}
          />
          <Button type="submit" variant="primary" loading={sending === 'id'}>
            ارسال
          </Button>
        </div>
        <p className="text-[11px] text-slate-500">دانشجویان آزمایشی سرور mock: 1، 2 و 3</p>
        {error && <p className="text-xs text-rose-600">{error}</p>}
      </form>
    )
  }

  const a = request.assessment
  return (
    <div className="mt-3 space-y-3 rounded-xl border border-pink-200 bg-pink-50/60 p-3 dark:border-pink-900 dark:bg-pink-950/30">
      <div className="flex items-center gap-2 text-sm font-semibold text-pink-700 dark:text-pink-300">
        <Gavel className="size-4" /> بررسی انسانی لازم است: {request.question}
      </div>
      {a && (
        <div className="space-y-1.5 rounded-lg bg-white p-3 text-sm dark:bg-slate-900">
          <div className="flex flex-wrap gap-1.5">
            <Badge tone="amber">{a.complaint_type}</Badge>
            <Badge tone={a.severity === 'high' ? 'rose' : a.severity === 'medium' ? 'amber' : 'slate'}>شدت: {a.severity}</Badge>
          </div>
          <p dir="auto">{a.summary}</p>
          <ul className="list-disc ps-5 text-xs text-slate-600 dark:text-slate-400" dir="auto">
            {a.key_points.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
          <p className="text-xs" dir="auto">
            <b>پیشنهاد AI:</b> {a.recommendation}
          </p>
        </div>
      )}
      <div className="grid gap-2 sm:grid-cols-2">
        <input className={inputClass} placeholder="نام بررسی‌کننده" value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
        <input className={inputClass} placeholder="یادداشت برای دانشجو (اختیاری)" value={notes} onChange={(e) => setNotes(e.target.value)} />
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="danger" loading={sending === 'approve'} onClick={() => send({ decision: 'approve', reviewer, notes }, 'approve')}>
          تأیید (کنار گذاشتن استاد)
        </Button>
        <Button loading={sending === 'reject'} onClick={() => send({ decision: 'reject', reviewer, notes }, 'reject')}>
          رد درخواست
        </Button>
        <Button variant="primary" loading={sending === 'investigate'} onClick={() => send({ decision: 'investigate', reviewer, notes }, 'investigate')}>
          بررسی رسمی
        </Button>
      </div>
      {error && <p className="text-xs text-rose-600">{error}</p>}
    </div>
  )
}

// ------------------------------------------------------------------ composer & empty state

export function Composer({
  onSend,
  onOpenTools,
  busy,
  disabled,
}: {
  onSend: (text: string) => void
  onOpenTools: () => void
  busy: boolean
  disabled?: boolean
}) {
  const [text, setText] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`
  }, [text])

  const submit = () => {
    const t = text.trim()
    if (!t || busy || disabled) return
    onSend(t)
    setText('')
  }

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pb-4">
      <div className="rounded-2xl border border-slate-200 bg-white p-2 shadow-sm transition focus-within:border-indigo-300 focus-within:ring-4 focus-within:ring-indigo-500/10 dark:border-slate-700 dark:bg-slate-900">
        <textarea
          ref={ref}
          dir="auto"
          rows={1}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              submit()
            }
          }}
          placeholder={busy ? 'در حال پردازش پیام قبلی…' : 'پیام خود را بنویسید… (Enter ارسال، Shift+Enter خط جدید)'}
          className="block max-h-56 w-full resize-none bg-transparent px-2 py-1.5 text-[15px] leading-7 outline-none placeholder:text-slate-400"
        />
        <div className="flex items-center gap-1 pt-1">
          <Button size="sm" variant="ghost" onClick={onOpenTools} title="فراخوانی مستقیم ابزارهای MCP">
            <Plug className="size-3.5" /> ابزارهای MCP
          </Button>
          <div className="flex-1" />
          <button
            onClick={submit}
            disabled={!text.trim() || busy || disabled}
            aria-label="ارسال"
            className="flex size-9 items-center justify-center rounded-xl bg-indigo-600 text-white transition hover:bg-indigo-500 disabled:bg-slate-200 disabled:text-slate-400 dark:disabled:bg-slate-800"
          >
            {busy ? <Spinner /> : <ArrowUp className="size-4" />}
          </button>
        </div>
      </div>
      <p className="mt-1.5 text-center text-[11px] text-slate-400">
        پاسخ‌ها توسط agentهای CrewAI تولید می‌شوند و ممکن است خطا داشته باشند.
      </p>
    </div>
  )
}

export function EmptyState({ samples, onPick }: { samples: Sample[]; onPick: (s: Sample) => void }) {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col items-center px-4 py-10 text-center">
      <div className="flex size-14 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-lg">
        <Bot className="size-7" />
      </div>
      <h1 className="mt-4 text-2xl font-extrabold">پشتیبانی هوشمند آموزشگاه</h1>
      <p className="mt-2 max-w-xl text-sm leading-7 text-slate-500">
        پیام شما توسط یک <b>CrewAI Flow</b> با ۱۰ agent در ۵ تیم (پذیرش، فنی، حقوقی، مالی، منابع انسانی) پردازش می‌شود. تیم‌های مالی و
        منابع انسانی اطلاعات را از طریق <b>MCP hub</b> سازمان می‌گیرند و تصمیم‌های حساس با <b>انسان</b> است. همه مراحل را در پنل «پشت صحنه» به‌صورت زنده ببینید.
      </p>
      <div className="mt-8 grid w-full gap-2 sm:grid-cols-2">
        {samples.map((s) => (
          <button
            key={s.key}
            onClick={() => onPick(s)}
            className="group rounded-xl border border-slate-200 bg-white p-3 text-start transition hover:border-indigo-300 hover:shadow-md dark:border-slate-800 dark:bg-slate-900 dark:hover:border-indigo-700"
          >
            <div className="text-xs font-bold text-indigo-600 dark:text-indigo-400">{s.title}</div>
            <div className="mt-1 line-clamp-2 text-[13px] leading-6 text-slate-600 dark:text-slate-400">{s.message}</div>
          </button>
        ))}
      </div>
    </div>
  )
}
