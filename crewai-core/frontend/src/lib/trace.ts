/**
 * Turns the flat list of CrewAI events of a run into:
 *  - a tree of steps  (flow > method > crew > task > agent > LLM / tool / MCP)
 *  - the status of every SupportFlow method (for the schematic flow diagram)
 *
 * CrewAI gives every "started" event an id and a `parent` (the enclosing
 * scope); the matching "completed/failed" event points back to it with `start`.
 */
import type { FlowEdge, FlowGraph, KnowledgeSearch, McpCallSummary, TraceEvent } from './types'

export type StepKind =
  | 'flow'
  | 'method'
  | 'crew'
  | 'task'
  | 'agent'
  | 'llm'
  | 'tool'
  | 'mcp_tool'
  | 'mcp_connect'
  | 'knowledge'
  | 'input'
  | 'guardrail'
  | 'lifecycle'

export type StepStatus = 'running' | 'done' | 'failed' | 'waiting' | 'info'

export interface Step {
  id: string
  kind: StepKind
  status: StepStatus
  title: string
  subtitle?: string
  startTs: number
  endTs?: number
  data: Record<string, any>
  endData?: Record<string, any>
  parentId: string | null
  children: Step[]
  events: TraceEvent[]
  /** Role of the agent this step runs under (if any). */
  agent?: string
}

const START: Record<string, StepKind> = {
  flow_started: 'flow',
  method_execution_started: 'method',
  crew_kickoff_started: 'crew',
  task_started: 'task',
  agent_execution_started: 'agent',
  llm_call_started: 'llm',
  tool_usage_started: 'tool',
  mcp_connection_started: 'mcp_connect',
  mcp_tool_execution_started: 'mcp_tool',
  knowledge_search_query_started: 'knowledge',
  rag_search_started: 'knowledge',
}

const END_STATUS: Record<string, StepStatus> = {
  flow_finished: 'done',
  method_execution_finished: 'done',
  method_execution_failed: 'failed',
  crew_kickoff_completed: 'done',
  crew_kickoff_failed: 'failed',
  task_completed: 'done',
  task_failed: 'failed',
  agent_execution_completed: 'done',
  agent_execution_error: 'failed',
  llm_call_completed: 'done',
  llm_call_failed: 'failed',
  tool_usage_finished: 'done',
  tool_usage_error: 'failed',
  mcp_connection_completed: 'done',
  mcp_connection_failed: 'failed',
  mcp_tool_execution_completed: 'done',
  mcp_tool_execution_failed: 'failed',
  knowledge_search_query_completed: 'done',
  knowledge_search_query_failed: 'failed',
  rag_search_completed: 'done',
  rag_search_failed: 'failed',
}

const MODE_LABEL: Record<string, string> = { hybrid: 'هیبرید', semantic: 'معنایی', keyword: 'کلیدواژه‌ای' }

/** Who ran a knowledge-base search: a Flow step, an agent's tool, the API... */
export function ragCallerLabel(caller?: string | null) {
  if (!caller) return ''
  if (caller.startsWith('flow:')) return `مرحله Flow (${caller.slice(5)})`
  if (caller.startsWith('tool:')) return 'ابزار agent'
  return caller
}

export const KIND_LABEL: Record<StepKind, string> = {
  flow: 'Flow',
  method: 'مرحله Flow',
  crew: 'Crew',
  task: 'Task',
  agent: 'Agent',
  llm: 'LLM',
  tool: 'ابزار',
  mcp_tool: 'MCP',
  mcp_connect: 'اتصال MCP',
  knowledge: 'پایگاه دانش (RAG)',
  input: 'ورودی انسانی',
  guardrail: 'گاردریل',
  lifecycle: 'درخواست',
}

/** Titles of the guard runs (event guardrail_check, field `guard`). */
export const GUARD_TITLE: Record<string, string> = {
  input: 'گاردریل ورودی',
  output: 'گاردریل خروجی',
  indirect_injection: 'بررسی متن بازیابی‌شده (تزریق غیرمستقیم)',
  grant_issued: 'صدور مجوز ابزار (امضای RSA)',
  tool_authorization: 'بررسی مجوز فراخوانی ابزار',
  tool_result: 'بررسی داده بازگشتی ابزار',
  task_guardrail: 'گاردریل Task (اصلاح پاسخ توسط agent)',
  run_budget: 'سقف منابع درخواست',
}

export const ACTION_LABEL: Record<string, string> = {
  allow: 'مجاز',
  log: 'فقط ثبت',
  redact: 'حذف اطلاعات حساس',
  sanitize: 'پاک‌سازی',
  filter: 'حذف / رد',
  fix: 'اصلاح',
  annotate: 'علامت‌گذاری',
  reask: 'درخواست اصلاح',
  block: 'مسدود',
}

export const clean = (s: unknown) => (typeof s === 'string' ? s.replace(/\s+/g, ' ').trim() : '')

/** "org-mcp-hub › hr-system" for hub tools, the server name otherwise. */
export function mcpPath(d: { hub?: string | null; service?: string | null; server?: string | null }) {
  if (d.hub) return d.service ? `${d.hub} › ${d.service}` : d.hub
  return d.server ? `سرور ${d.server}` : 'MCP'
}

/** MCP tool calls of a run, built from its events (same shape the backend saves on the message). */
export function mcpCallsFromEvents(events: TraceEvent[]): McpCallSummary[] {
  const byId = new Map(events.map((e) => [e.id, e]))
  // MCP events carry no agent role: walk up the parents to the agent.
  const agentOf = (ev: TraceEvent | undefined): string | null => {
    for (let i = 0; ev && i < 30; i++) {
      if (ev.agent) return ev.agent
      if (ev.type === 'agent_execution_started') return ev.data?.agent ?? null
      ev = ev.parent ? byId.get(ev.parent) : undefined
    }
    return null
  }
  const calls = new Map<string, McpCallSummary>()
  for (const ev of events) {
    const d = ev.data ?? {}
    if (ev.type === 'mcp_tool_execution_started') {
      calls.set(ev.id, {
        id: ev.id,
        hub: d.hub,
        server: d.server,
        service: d.service,
        service_title: d.service_title,
        tool: d.tool,
        tool_title: d.tool_title,
        args: d.args,
        agent: agentOf(ev),
        status: 'running',
      })
    } else if ((ev.type === 'mcp_tool_execution_completed' || ev.type === 'mcp_tool_execution_failed') && ev.start) {
      const call = calls.get(ev.start)
      if (call) {
        call.status = ev.type.endsWith('completed') ? 'done' : 'failed'
        call.duration_ms = d.duration_ms
        if ('result' in d) call.result = d.result
        if (d.error) call.error = d.error
      }
    }
  }
  return [...calls.values()]
}

/** Knowledge-base searches of a run (same shape the backend saves on the message). */
export function knowledgeFromEvents(events: TraceEvent[]): KnowledgeSearch[] {
  return events
    .filter((ev) => ev.type === 'rag_search_completed')
    .map((ev) => ({
      id: ev.id,
      query: ev.data.query,
      mode: ev.data.mode,
      caller: ev.data.caller,
      results: ev.data.results ?? [],
    }))
}

function titleFor(kind: StepKind, ev: TraceEvent, methodLabels: Record<string, string>): [string, string?] {
  const d = ev.data
  switch (kind) {
    case 'flow':
      return [d.flow ?? 'Flow', 'شروع جریان']
    case 'method':
      return [methodLabels[d.method] ?? d.method, d.method]
    case 'crew':
      return [d.crew ?? 'Crew']
    case 'task':
      return [clean(d.task) || 'task', clean(d.agent)]
    case 'agent':
      return [clean(d.agent) || clean(ev.agent) || 'agent', d.tools?.length ? `ابزارها: ${d.tools.join('، ')}` : undefined]
    case 'llm':
      return [`فراخوانی ${d.model ?? 'LLM'}`, clean(ev.agent)]
    case 'tool':
      // Hub tools: "<hub prefix>_<service>_<tool>" -> readable title + where it lives
      if (d.mcp) return [d.mcp.tool_title ?? d.mcp.tool, `ابزار MCP · ${mcpPath(d.mcp)}`]
      return [d.tool ?? 'tool', clean(ev.agent)]
    case 'mcp_tool':
      return [d.tool_title ?? d.tool ?? 'MCP tool', mcpPath(d)]
    case 'mcp_connect':
      return [`اتصال به ${d.hub ?? d.server}`, d.transport]
    case 'knowledge':
      if (ev.type === 'rag_search_started')
        return [
          `جستجو در پایگاه دانش · ${MODE_LABEL[d.mode] ?? d.mode}`,
          [clean(d.query).slice(0, 80), d.domains?.length ? `دامنه: ${d.domains.join('، ')}` : ''].filter(Boolean).join(' · '),
        ]
      return ['جستجو در دانش (CrewAI)', clean(ev.agent)]
    default:
      return [ev.type]
  }
}

function lifecycleTitle(ev: TraceEvent): [StepKind, string, StepStatus, string?] {
  const d = ev.data
  switch (ev.type) {
    case 'run_started':
      return ['lifecycle', 'دریافت پیام', 'info', d.student_id ? `شماره دانشجویی: ${d.student_id}` : undefined]
    case 'run_completed':
      return ['lifecycle', 'پاسخ نهایی آماده شد', 'done', d.handled_by]
    case 'run_failed':
      return ['lifecycle', 'خطا در پردازش', 'failed', d.error]
    case 'input_requested':
      return [
        'input',
        d.kind === 'human_review' ? 'منتظر تصمیم بررسی‌کننده انسانی' : 'درخواست شماره دانشجویی',
        'waiting',
        d.kind === 'student_id' ? `تلاش ${d.attempt} از ${d.max_attempts}` : undefined,
      ]
    case 'input_timeout':
      return ['input', 'پایان مهلت پاسخ', 'failed']
    case 'guardrail_check': {
      const findings: { title?: string; check: string; action: string }[] = d.findings ?? []
      const blocked = d.action === 'block' || d.action === 'filter'
      const changed = !blocked && findings.length > 0
      const summary = findings.length
        ? findings.map((f) => `${f.title ?? f.check}: ${ACTION_LABEL[f.action] ?? f.action}`).join('، ')
        : d.guard === 'grant_issued'
          ? `${d.details?.grant?.crew ?? ''} · ${(d.details?.grant?.tools ?? []).length} ابزار · سقف ${d.details?.grant?.max_calls ?? '-'} فراخوانی`
          : d.guard === 'tool_authorization'
            ? `${d.details?.tool ?? ''} · مجاز`
            : 'بدون مورد'
      return ['guardrail', GUARD_TITLE[d.guard] ?? d.guard, blocked ? 'failed' : changed ? 'info' : 'done', summary]
    }
    default:
      return ['lifecycle', ev.type, 'info']
  }
}

export interface TraceTree {
  roots: Step[]
  byId: Map<string, Step>
  sorted: TraceEvent[]
}

/** Labels and crew names of the flow methods, taken from the flow graph. */
export function graphMaps(graph: FlowGraph | undefined) {
  const labels: Record<string, string> = {}
  const crews: Record<string, string> = {}
  for (const n of graph?.nodes ?? []) {
    labels[n.id] = n.label
    if (n.crew) crews[n.id] = n.crew
  }
  return { labels, crews }
}

export function buildTree(
  events: TraceEvent[],
  methodLabels: Record<string, string> = {},
  methodCrews: Record<string, string> = {},
): TraceTree {
  const sorted = [...events].sort((a, b) => a.ts - b.ts || (a.seq ?? 0) - (b.seq ?? 0) || a.n - b.n)
  const byId = new Map<string, Step>()
  const order: Step[] = []
  // Since CrewAI 1.15 every agent runs inside an internal "AgentExecutor" flow.
  // Those nested flows are hidden: their children are attached to the agent.
  const alias = new Map<string, string | null>()

  for (const ev of sorted) {
    if (ev.type === 'llm_stream_chunk') continue
    if (ev.type === 'flow_started' && ev.parent) {
      alias.set(ev.id, ev.parent)
      continue
    }
    if (ev.type === 'flow_finished' && ev.start && alias.has(ev.start)) continue
    const kind = START[ev.type]
    if (kind) {
      const [title, subtitle] = titleFor(kind, ev, methodLabels)
      const step: Step = {
        id: ev.id,
        kind,
        status: 'running',
        title,
        subtitle,
        startTs: ev.ts,
        data: ev.data,
        parentId: ev.parent,
        children: [],
        events: [ev],
      }
      byId.set(ev.id, step)
      order.push(step)
      continue
    }

    const endStatus = END_STATUS[ev.type]
    if (endStatus) {
      const started = ev.start ? byId.get(ev.start) : undefined
      if (started) {
        started.status = endStatus
        started.endTs = ev.ts
        started.endData = ev.data
        started.events.push(ev)
        continue
      }
      // An end event without its start (e.g. a retry): show it on its own.
      if (ev.type === 'llm_call_failed' || ev.type === 'flow_finished') continue
    }

    if (ev.type === 'input_received') {
      const req = [...order].reverse().find((s) => s.kind === 'input' && s.status === 'waiting')
      if (req) {
        req.status = 'done'
        req.endTs = ev.ts
        req.endData = ev.data
        req.events.push(ev)
      }
      continue
    }

    const [k, title, status, subtitle] = endStatus
      ? (['lifecycle', ev.type, endStatus, ev.data.error] as [StepKind, string, StepStatus, string])
      : lifecycleTitle(ev)
    const step: Step = {
      id: ev.id,
      kind: k,
      status,
      title,
      subtitle,
      startTs: ev.ts,
      endTs: status === 'waiting' ? undefined : ev.ts,
      data: ev.data,
      parentId: ev.parent,
      children: [],
      events: [ev],
    }
    byId.set(ev.id, step)
    order.push(step)
  }

  const resolve = (id: string | null): string | null => {
    let current = id
    for (let i = 0; current && alias.has(current) && i < 20; i++) current = alias.get(current) ?? null
    return current
  }
  const roots: Step[] = []
  for (const step of order) {
    step.parentId = resolve(step.parentId)
    const parent = step.parentId ? byId.get(step.parentId) : undefined
    // Crews built without @crew are just called "crew": use the flow graph's name.
    if (step.kind === 'crew' && step.title === 'crew' && parent?.kind === 'method') {
      step.title = methodCrews[parent.data.method] ?? step.title
    }
    if (parent && parent !== step) parent.children.push(step)
    else roots.push(step)
  }
  const settle = (s: Step, agent?: string) => {
    s.agent = s.kind === 'agent' ? s.title : agent
    s.children.sort((a, b) => a.startTs - b.startTs)
    s.children.forEach((c) => settle(c, s.agent))
  }
  roots.sort((a, b) => a.startTs - b.startTs).forEach((r) => settle(r))
  return { roots, byId, sorted }
}

/** The deepest step that is still running: what the system is doing right now. */
export function currentStep(tree: TraceTree): Step[] {
  const path: Step[] = []
  let level = tree.roots
  for (;;) {
    const active = [...level].reverse().find((s) => s.status === 'running' || s.status === 'waiting')
    if (!active) break
    path.push(active)
    level = active.children
  }
  return path
}

export function descendants(step: Step): Step[] {
  const out: Step[] = []
  const walk = (s: Step) => s.children.forEach((c) => (out.push(c), walk(c)))
  walk(step)
  return out
}

// ------------------------------------------------------------------ flow diagram
export type NodeStatus = 'idle' | 'running' | 'done' | 'failed' | 'waiting'

export interface MethodRun {
  status: NodeStatus
  result?: unknown
  step?: Step
  agents: { role: string; status: StepStatus }[]
  llmCalls: number
  toolCalls: number
  mcpCalls: number
  knowledge: number
}

export interface FlowRunView {
  methods: Record<string, MethodRun>
  takenEdges: Set<string>
}

export function flowView(tree: TraceTree, graph: FlowGraph | undefined): FlowRunView {
  const methods: Record<string, MethodRun> = {}
  for (const step of tree.byId.values()) {
    if (step.kind !== 'method' || (graph && step.data.flow && step.data.flow !== graph.name)) continue
    const name: string = step.data.method
    const desc = descendants(step)
    const waiting = desc.some((s) => s.kind === 'input' && s.status === 'waiting')
    const agents = new Map<string, StepStatus>()
    desc.filter((s) => s.kind === 'agent').forEach((s) => agents.set(s.title, s.status))
    methods[name] = {
      status: waiting ? 'waiting' : step.status === 'info' ? 'done' : (step.status as NodeStatus),
      result: step.endData?.result,
      step,
      agents: [...agents].map(([role, status]) => ({ role, status })),
      llmCalls: desc.filter((s) => s.kind === 'llm').length,
      toolCalls: desc.filter((s) => s.kind === 'tool').length,
      mcpCalls: desc.filter((s) => s.kind === 'mcp_tool').length,
      knowledge: desc.filter((s) => s.kind === 'knowledge').length,
    }
  }

  const takenEdges = new Set<string>()
  for (const edge of graph?.edges ?? []) {
    if (isTaken(edge, methods)) takenEdges.add(edge.id)
  }
  return { methods, takenEdges }
}

function isTaken(edge: FlowEdge, methods: Record<string, MethodRun>) {
  const src = methods[edge.source]
  const tgt = methods[edge.target]
  if (!src || src.status !== 'done' || !tgt) return false
  if (!edge.is_router_path) return true
  return String(src.result) === edge.label
}

// ------------------------------------------------------------------ stats
export interface RunStats {
  llmCalls: number
  toolCalls: number
  mcpCalls: number
  knowledge: number
  agents: number
  tokens: number
  durationMs?: number
}

export function runStats(tree: TraceTree): RunStats {
  const steps = [...tree.byId.values()]
  let tokens = 0
  for (const s of steps) {
    if (s.kind !== 'llm') continue
    const u = s.endData?.usage
    if (u && typeof u === 'object') tokens += Number(u.total_tokens ?? (u.prompt_tokens ?? 0) + (u.completion_tokens ?? 0)) || 0
  }
  const first = tree.sorted[0]?.ts
  const last = tree.sorted.at(-1)?.ts
  return {
    llmCalls: steps.filter((s) => s.kind === 'llm').length,
    toolCalls: steps.filter((s) => s.kind === 'tool').length,
    mcpCalls: steps.filter((s) => s.kind === 'mcp_tool').length,
    knowledge: steps.filter((s) => s.kind === 'knowledge').length,
    agents: steps.filter((s) => s.kind === 'agent').length,
    tokens,
    durationMs: first && last ? (last - first) * 1000 : undefined,
  }
}

export function formatDuration(ms?: number) {
  if (ms === undefined || Number.isNaN(ms)) return ''
  if (ms < 1000) return `${Math.round(ms)}ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`
  return `${Math.floor(ms / 60_000)}m ${Math.round((ms % 60_000) / 1000)}s`
}
