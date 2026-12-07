import { IdCard, LogOut, Menu, PanelLeftClose, PanelLeftOpen, Plug, X } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Composer, EmptyState, MessageList } from './components/Chat'
import { KnowledgePage } from './components/KnowledgePage'
import { McpBrowser } from './components/McpBrowser'
import { Sidebar } from './components/Sidebar'
import { TracePanel } from './components/TracePanel'
import { cx, IconButton, Modal } from './components/ui'
import { api } from './lib/api'
import { followRun, onRunFinished, useRun } from './lib/runStore'
import type { Conversation, ConversationSummary, FlowGraph, Health, Sample } from './lib/types'

type Route = { view: 'chat'; id: string | null } | { view: 'mcp' } | { view: 'kb' }

function parseHash(): Route {
  const h = window.location.hash.replace(/^#\/?/, '')
  if (h === 'mcp') return { view: 'mcp' }
  if (h === 'kb') return { view: 'kb' }
  const m = h.match(/^c\/([a-z0-9]+)$/)
  return { view: 'chat', id: m ? m[1] : null }
}

function storage(key: string, fallback: string) {
  try {
    return localStorage.getItem(key) ?? fallback
  } catch {
    return fallback
  }
}
function store(key: string, value: string) {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* private mode */
  }
}

export default function App() {
  const [route, setRoute] = useState<Route>(parseHash)
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [conversation, setConversation] = useState<Conversation | null>(null)
  const [graph, setGraph] = useState<FlowGraph>()
  const [samples, setSamples] = useState<Sample[]>([])
  const [health, setHealth] = useState<Health | null | undefined>(undefined)
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const [traceOpen, setTraceOpen] = useState(() => storage('traceOpen', '1') === '1')
  const [traceFull, setTraceFull] = useState(false)
  const toggleTraceFull = useCallback(() => setTraceFull((f) => !f), [])
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [toolsOpen, setToolsOpen] = useState(false)
  const [dark, setDark] = useState(() => storage('theme', '') === 'dark' || (!storage('theme', '') && matchMedia('(prefers-color-scheme: dark)').matches))
  const [studentDraft, setStudentDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const activeId = route.view === 'chat' ? route.id : null
  const activeRef = useRef(activeId)
  activeRef.current = activeId

  // ---------- bootstrap ----------
  useEffect(() => {
    const onHash = () => setRoute(parseHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    store('theme', dark ? 'dark' : 'light')
  }, [dark])

  useEffect(() => store('traceOpen', traceOpen ? '1' : '0'), [traceOpen])

  const refreshList = useCallback(() => api.conversations().then(setConversations).catch(() => {}), [])

  // The backend may still be starting (CrewAI imports take a few seconds): retry.
  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>
    const load = async (attempt: number) => {
      try {
        const [h, g, s] = await Promise.all([api.health(), api.flowGraph(), api.samples()])
        if (cancelled) return
        setHealth(h)
        setGraph(g)
        setSamples(s)
        refreshList()
      } catch {
        if (cancelled) return
        setHealth(null)
        timer = setTimeout(() => load(attempt + 1), Math.min(1000 * 2 ** attempt, 10_000))
      }
    }
    load(0)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [refreshList])

  const loadConversation = useCallback(async (id: string) => {
    try {
      const conv = await api.conversation(id)
      if (activeRef.current === id) setConversation(conv)
      return conv
    } catch {
      if (activeRef.current === id) navigate({ view: 'chat', id: null })
      return null
    }
  }, [])

  // open conversation from the URL
  useEffect(() => {
    setError(null)
    if (!activeId) {
      setConversation(null)
      setSelectedRunId(null)
      return
    }
    if (conversation?.id === activeId) return
    setConversation(null)
    loadConversation(activeId).then((conv) => {
      const lastRun = conv?.messages.filter((m) => m.role === 'assistant' && m.run_id).at(-1)?.run_id ?? null
      setSelectedRunId(lastRun)
      if (lastRun) followRun(lastRun)
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId])

  useEffect(() => {
    setStudentDraft(conversation?.student_id ?? (activeId ? '' : studentDraft))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversation?.id, conversation?.student_id])

  // when a run finishes, reload its conversation (final answer, student ID, title)
  useEffect(
    () =>
      onRunFinished(() => {
        if (activeRef.current) loadConversation(activeRef.current)
        refreshList()
      }),
    [loadConversation, refreshList],
  )

  // ---------- actions ----------
  function navigate(r: Route) {
    window.location.hash = r.view === 'mcp' ? '#/mcp' : r.view === 'kb' ? '#/kb' : r.id ? `#/c/${r.id}` : '#/'
    setRoute(r)
    setSidebarOpen(false)
  }

  const send = async (text: string) => {
    setSending(true)
    setError(null)
    try {
      const res = await api.chat(text, activeId, studentDraft)
      followRun(res.run.id)
      setSelectedRunId(res.run.id)
      setConversation(res.conversation)
      if (res.conversation.id !== activeId) {
        activeRef.current = res.conversation.id
        navigate({ view: 'chat', id: res.conversation.id })
      }
      refreshList()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSending(false)
    }
  }

  const saveStudentId = async () => {
    if (!conversation || studentDraft === conversation.student_id) return
    const conv = await api.updateConversation(conversation.id, { student_id: studentDraft.trim() })
    setConversation(conv)
    refreshList()
  }

  const openTools = async () => {
    if (!activeId) {
      const conv = await api.createConversation(studentDraft)
      activeRef.current = conv.id
      setConversation(conv)
      navigate({ view: 'chat', id: conv.id })
      refreshList()
    }
    setToolsOpen(true)
  }

  const showTrace = (runId: string) => {
    followRun(runId)
    setSelectedRunId(runId)
    setTraceOpen(true)
  }

  // ---------- derived ----------
  const methodLabels = useMemo(() => Object.fromEntries((graph?.nodes ?? []).map((n) => [n.id, n.label])), [graph])
  const lastAssistant = conversation?.messages.filter((m) => m.role === 'assistant').at(-1)
  const lastRun = useRun(lastAssistant?.run_id)
  const busy =
    sending ||
    (!!lastAssistant &&
      (lastAssistant.status === 'running' || lastAssistant.status === 'waiting_input') &&
      lastRun?.status !== 'completed' &&
      lastRun?.status !== 'failed')
  const messages = conversation?.messages ?? []

  return (
    <div className="flex h-full overflow-hidden">
      {/* sidebar */}
      <div
        className={cx(
          'fixed inset-y-0 start-0 z-40 w-72 shrink-0 border-e border-slate-200 transition-transform md:static md:translate-x-0 dark:border-slate-800',
          sidebarOpen ? 'translate-x-0' : 'translate-x-full md:translate-x-0',
        )}
      >
        <Sidebar
          conversations={conversations}
          activeId={activeId}
          view={route.view}
          health={health}
          dark={dark}
          onToggleDark={() => setDark((d) => !d)}
          onNew={() => navigate({ view: 'chat', id: null })}
          onOpen={(id) => navigate({ view: 'chat', id })}
          onOpenMcp={() => navigate({ view: 'mcp' })}
          onOpenKb={() => navigate({ view: 'kb' })}
          onRename={async (id, title) => {
            await api.updateConversation(id, { title })
            refreshList()
            if (id === activeId) loadConversation(id)
          }}
          onDelete={async (id) => {
            await api.deleteConversation(id)
            refreshList()
            if (id === activeId) navigate({ view: 'chat', id: null })
          }}
        />
      </div>
      {sidebarOpen && <div className="fixed inset-0 z-30 bg-slate-950/40 md:hidden" onClick={() => setSidebarOpen(false)} />}

      {/* main */}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-2 border-b border-slate-200 bg-white/80 px-3 backdrop-blur dark:border-slate-800 dark:bg-slate-950/80">
          <IconButton title="منو" className="md:hidden" onClick={() => setSidebarOpen(true)}>
            <Menu className="size-5" />
          </IconButton>
          <h1 className="min-w-0 flex-1 truncate text-sm font-bold" dir="auto">
            {route.view === 'mcp'
              ? 'سرورها و ابزارهای MCP'
              : route.view === 'kb'
                ? 'پایگاه دانش (RAG)'
                : conversation?.title ?? 'گفتگوی جدید'}
          </h1>
          <label
            className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
            title="شماره دانشجویی (برای درخواست‌های مالی و ابزارهای MCP مالی)"
          >
            <IdCard className="size-4 text-slate-400" />
            <span className="hidden text-slate-500 sm:inline">شماره دانشجویی</span>
            <input
              dir="ltr"
              inputMode="numeric"
              value={studentDraft}
              onChange={(e) => setStudentDraft(e.target.value)}
              onBlur={saveStudentId}
              onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
              placeholder="—"
              className="w-14 bg-transparent text-center font-mono outline-none"
            />
          </label>
          {route.view === 'chat' && (
            <IconButton title={traceOpen ? 'بستن پنل پشت صحنه' : 'نمایش پشت صحنه'} onClick={() => setTraceOpen((o) => !o)}>
              {traceOpen ? <PanelLeftClose className="size-5" /> : <PanelLeftOpen className="size-5" />}
            </IconButton>
          )}
          {health?.auth?.enabled && (
            <IconButton title="خروج" onClick={() => window.location.assign('/auth/logout')}>
              <LogOut className="size-5" />
            </IconButton>
          )}
        </header>

        {route.view === 'kb' ? (
          <div className="min-h-0 flex-1 overflow-y-auto p-4 md:p-6">
            <div className="mx-auto max-w-6xl">
              <KnowledgePage />
            </div>
          </div>
        ) : route.view === 'mcp' ? (
          <div className="min-h-0 flex-1 overflow-y-auto p-4 md:p-6">
            <div className="mx-auto max-w-6xl space-y-4">
              <p className="max-w-3xl text-sm leading-7 text-slate-500">
                ابزارهای سرورهای MCP را مستقیماً فراخوانی کنید. سرورهای داخلی از طریق MCP hub سازمان وصل می‌شوند:{' '}
                <code className="font-mono">academy-finance</code> همان سرویسی است که <code className="font-mono">finance_analyst</code> استفاده
                می‌کند (با قفل شماره دانشجویی) و <code className="font-mono">hr-system</code> همان ابزارهای فقط‌خواندنی{' '}
                <code className="font-mono">hr_analyst</code> را دارد؛ همان محدودیت‌های agentها اینجا هم اعمال می‌شود. می‌توانید سرورهای MCP دیگر
                را هم اضافه کنید.
              </p>
              <McpBrowser studentId={studentDraft} />
            </div>
          </div>
        ) : (
          <>
            <div className="min-h-0 flex-1 overflow-y-auto">
              {messages.length === 0 ? (
                activeId && !conversation ? null : <EmptyState samples={samples} onPick={(s) => send(s.message)} />
              ) : (
                <MessageList
                  messages={messages}
                  methodLabels={methodLabels}
                  selectedRunId={traceOpen ? selectedRunId : null}
                  onShowTrace={showTrace}
                  onRetry={send}
                />
              )}
            </div>
            {error && (
              <div className="mx-auto mb-2 flex w-full max-w-3xl items-center gap-2 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:bg-rose-950 dark:text-rose-300">
                <span className="flex-1">{error}</span>
                <IconButton title="بستن" onClick={() => setError(null)}>
                  <X className="size-4" />
                </IconButton>
              </div>
            )}
            <Composer onSend={send} onOpenTools={openTools} busy={busy} disabled={health === null} />
          </>
        )}
      </main>

      {/* behind the scenes */}
      {route.view === 'chat' && traceOpen && (
        <section
          className={cx(
            'border-s border-slate-200 dark:border-slate-800',
            traceFull
              ? 'fixed inset-0 z-40'
              : 'fixed inset-0 z-30 lg:static lg:inset-auto lg:z-auto lg:w-[44%] lg:max-w-[720px] lg:min-w-[420px]',
          )}
        >
          <TracePanel
            runId={selectedRunId}
            graph={graph}
            fullscreen={traceFull}
            onToggleFullscreen={toggleTraceFull}
            onClose={() => {
              setTraceFull(false)
              setTraceOpen(false)
            }}
          />
        </section>
      )}

      <Modal
        open={toolsOpen}
        onClose={() => setToolsOpen(false)}
        wide
        title={
          <span className="flex items-center gap-2">
            <Plug className="size-4 text-emerald-500" /> فراخوانی ابزار MCP در این گفتگو
          </span>
        }
      >
        <McpBrowser
          compact
          studentId={studentDraft}
          conversationId={activeId}
          onCalled={() => activeId && loadConversation(activeId)}
        />
      </Modal>
    </div>
  )
}
