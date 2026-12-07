import dagre from '@dagrejs/dagre'
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type ReactFlowInstance,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import {
  BookOpen,
  Bot,
  Check,
  Cpu,
  GitBranch,
  Hourglass,
  Inbox,
  Loader2,
  Plug,
  Scale,
  ShieldCheck,
  UserCheck,
  Users,
  Wallet,
  Wrench,
  X,
} from 'lucide-react'
import { memo, useEffect, useMemo, useRef } from 'react'
import type { FlowRunView, MethodRun, NodeStatus } from '../lib/trace'
import type { FlowGraph, FlowNode } from '../lib/types'
import { cx } from './ui'

const NODE_W = 236
const NODE_H = 104
const ROUTER_H = 62

export const TEAM_STYLE: Record<string, { color: string; icon: typeof Bot; name: string }> = {
  intake: { color: 'var(--color-team-intake)', icon: Inbox, name: 'پذیرش' },
  router: { color: 'var(--color-team-router)', icon: GitBranch, name: 'مسیریاب' },
  technical: { color: 'var(--color-team-technical)', icon: Cpu, name: 'تیم فنی' },
  law: { color: 'var(--color-team-law)', icon: Scale, name: 'تیم حقوقی' },
  finance: { color: 'var(--color-team-finance)', icon: Wallet, name: 'تیم مالی' },
  hr: { color: 'var(--color-team-hr)', icon: Users, name: 'تیم منابع انسانی' },
  human: { color: 'var(--color-team-human)', icon: UserCheck, name: 'انسان' },
  guardrail: { color: 'var(--color-team-guardrail)', icon: ShieldCheck, name: 'گاردریل' },
}

type MethodNodeData = { node: FlowNode; run?: MethodRun; selected: boolean; anyRun: boolean }

function StatusIcon({ status }: { status: NodeStatus }) {
  switch (status) {
    case 'running':
      return <Loader2 className="size-4 animate-spin text-indigo-500" />
    case 'done':
      return <Check className="size-4 text-emerald-500" />
    case 'failed':
      return <X className="size-4 text-rose-500" />
    case 'waiting':
      return <Hourglass className="size-4 animate-pulse text-pink-500" />
    default:
      return null
  }
}

const MethodNode = memo(function MethodNode({ data }: NodeProps<Node<MethodNodeData>>) {
  const { node, run, selected, anyRun } = data
  const team = TEAM_STYLE[node.team ?? 'router']
  const Icon = team.icon
  const status: NodeStatus = run?.status ?? 'idle'
  const dimmed = anyRun && status === 'idle'
  const isRouter = node.is_router

  return (
    <div
      dir="rtl"
      style={{ width: NODE_W, borderColor: status === 'idle' ? undefined : team.color }}
      className={cx(
        'relative rounded-xl border-2 bg-white text-start shadow-sm transition-all dark:bg-slate-900',
        status === 'idle' && 'border-slate-200 dark:border-slate-700',
        isRouter && 'border-dashed',
        dimmed && 'opacity-40',
        (status === 'running' || status === 'waiting') && 'animate-pulse-ring',
        selected && 'ring-2 ring-indigo-500 ring-offset-2 dark:ring-offset-slate-950',
      )}
    >
      <Handle type="target" position={Position.Top} className="!size-2 !border-0 !bg-slate-400" />
      <div className="flex items-center gap-2 px-3 pt-2">
        <span
          className="flex size-7 shrink-0 items-center justify-center rounded-lg text-white"
          style={{ background: team.color }}
        >
          <Icon className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-bold">{node.label}</div>
          <div className="truncate font-mono text-[10px] text-slate-400" dir="ltr">
            {node.id}
            {node.type === 'start' && ' · start'}
          </div>
        </div>
        <StatusIcon status={status} />
      </div>

      {isRouter ? (
        <div className="px-3 pt-1 pb-2 text-[10px] text-slate-500">
          {run?.result ? (
            <span>
              نتیجه: <b className="font-mono text-slate-700 dark:text-slate-200">{String(run.result)}</b>
            </span>
          ) : (
            <span className="truncate">{node.router_paths.join(' | ')}</span>
          )}
        </div>
      ) : (
        <div className="space-y-1 px-3 pt-1.5 pb-2">
          <div className="flex flex-wrap gap-1">
            {(node.agents ?? []).map((a) => (
              <span
                key={a}
                className="inline-flex items-center gap-0.5 rounded bg-slate-100 px-1.5 py-px font-mono text-[9.5px] text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                dir="ltr"
              >
                <Bot className="size-2.5" />
                {a}
              </span>
            ))}
            {node.team === 'human' && (
              <span className="rounded bg-pink-50 px-1.5 py-px text-[10px] text-pink-700 dark:bg-pink-950 dark:text-pink-300">
                human-in-the-loop
              </span>
            )}
            {!node.agents?.length && node.team !== 'human' && (
              <span className="text-[10px] text-slate-400">بدون agent (کد Python)</span>
            )}
          </div>
          <div className="flex flex-wrap gap-2 text-[10px] text-slate-500">
            {node.mcp && (
              <span
                className="inline-flex min-w-0 items-center gap-0.5 text-emerald-600"
                title={`MCP: ${node.mcp.join(', ')}`}
              >
                <Plug className="size-3 shrink-0" />
                <span className="truncate font-mono" dir="ltr">
                  {node.mcp.join(', ')}
                </span>
                {run?.mcpCalls ? <b className="shrink-0">×{run.mcpCalls}</b> : null}
              </span>
            )}
            {node.knowledge && (
              <span className="inline-flex items-center gap-0.5 text-teal-600" title={`پایگاه دانش: ${node.knowledge.join('، ')}`}>
                <BookOpen className="size-3" /> RAG{run?.knowledge ? ` ×${run.knowledge}` : ''}
              </span>
            )}
            {!!run?.llmCalls && <span>LLM ×{run.llmCalls}</span>}
            {!!run?.toolCalls && (
              <span className="inline-flex items-center gap-0.5">
                <Wrench className="size-3" />×{run.toolCalls}
              </span>
            )}
          </div>
        </div>
      )}
      <Handle type="source" position={Position.Bottom} className="!size-2 !border-0 !bg-slate-400" />
    </div>
  )
})

const nodeTypes = { method: MethodNode }

function layout(graph: FlowGraph) {
  const g = new dagre.graphlib.Graph()
  g.setGraph({ rankdir: 'TB', nodesep: 26, ranksep: 56, marginx: 10, marginy: 10 })
  g.setDefaultEdgeLabel(() => ({}))
  for (const n of graph.nodes) g.setNode(n.id, { width: NODE_W, height: n.is_router ? ROUTER_H : NODE_H })
  for (const e of graph.edges) g.setEdge(e.source, e.target)
  dagre.layout(g)
  const pos: Record<string, { x: number; y: number }> = {}
  for (const n of graph.nodes) {
    const p = g.node(n.id)
    pos[n.id] = { x: p.x - NODE_W / 2, y: p.y - (n.is_router ? ROUTER_H : NODE_H) / 2 }
  }
  return pos
}

export function FlowDiagram({
  graph,
  view,
  selectedMethod,
  onSelectMethod,
}: {
  graph: FlowGraph
  view?: FlowRunView
  selectedMethod?: string | null
  onSelectMethod?: (method: string) => void
}) {
  const positions = useMemo(() => layout(graph), [graph])
  const anyRun = !!view && Object.keys(view.methods).length > 0

  const nodes: Node<MethodNodeData>[] = useMemo(
    () =>
      graph.nodes.map((n) => ({
        id: n.id,
        type: 'method',
        position: positions[n.id],
        data: { node: n, run: view?.methods[n.id], selected: selectedMethod === n.id, anyRun },
        draggable: false,
      })),
    [graph, positions, view, selectedMethod, anyRun],
  )

  const edges: Edge[] = useMemo(
    () =>
      graph.edges.map((e) => {
        const taken = view?.takenEdges.has(e.id)
        const color = taken ? '#6366f1' : '#94a3b8'
        return {
          id: e.id,
          source: e.source,
          target: e.target,
          type: 'smoothstep',
          label: e.label ?? undefined,
          animated: taken,
          style: {
            stroke: color,
            strokeWidth: taken ? 2.5 : 1.2,
            strokeDasharray: taken ? undefined : e.is_router_path ? '5 4' : undefined,
            opacity: anyRun && !taken ? 0.45 : 1,
          },
          labelStyle: { fontSize: 10, fontFamily: 'JetBrains Mono, monospace', fill: taken ? '#4f46e5' : '#64748b' },
          labelBgPadding: [4, 2] as [number, number],
          labelBgBorderRadius: 4,
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
        }
      }),
    [graph, view, anyRun],
  )

  // refit when the panel changes size (full screen, window resize)
  const box = useRef<HTMLDivElement>(null)
  const flow = useRef<ReactFlowInstance<Node<MethodNodeData>, Edge> | null>(null)
  useEffect(() => {
    const el = box.current
    if (!el) return
    let frame = 0
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => flow.current?.fitView({ padding: 0.08, duration: 200 }))
    })
    observer.observe(el)
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
    }
  }, [])

  return (
    <div ref={box} dir="ltr" className="h-full w-full">
      <ReactFlow
        onInit={(instance) => (flow.current = instance)}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.08 }}
        minZoom={0.2}
        maxZoom={1.6}
        nodesConnectable={false}
        onNodeClick={(_, n) => onSelectMethod?.(n.id)}
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={18} size={1} color="#cbd5e1" />
        <Controls showInteractive={false} position="bottom-left" />
      </ReactFlow>
    </div>
  )
}

export function FlowLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
      {Object.entries(TEAM_STYLE).map(([k, t]) => (
        <span key={k} className="inline-flex items-center gap-1">
          <span className="size-2.5 rounded-full" style={{ background: t.color }} />
          {t.name}
        </span>
      ))}
      <span className="inline-flex items-center gap-1">
        <span className="h-0.5 w-5 rounded bg-indigo-500" /> مسیر طی‌شده
      </span>
    </div>
  )
}
