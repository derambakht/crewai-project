import { Lock, Play, ShieldAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { JsonSchema, McpCallResult, McpServer, McpTool } from '../lib/types'
import { DataView } from './DataView'
import { Badge, Button, cx, inputClass, JsonView } from './ui'

function baseSchema(s: JsonSchema): JsonSchema {
  if (s.anyOf?.length) return s.anyOf.find((x) => x.type !== 'null') ?? s.anyOf[0]
  return s
}
function typeOf(s: JsonSchema): string {
  const t = baseSchema(s).type
  return Array.isArray(t) ? t.find((x) => x !== 'null') ?? 'string' : t ?? 'string'
}

/** Form generated from the tool's JSON Schema + call + result. */
export function McpToolRunner({
  server,
  tool,
  studentId,
  conversationId,
  onCalled,
}: {
  server: McpServer
  tool: McpTool
  studentId: string
  conversationId?: string | null
  onCalled?: (result: McpCallResult) => void
}) {
  const props = tool.input_schema.properties ?? {}
  const required = new Set(tool.input_schema.required ?? [])
  const [values, setValues] = useState<Record<string, string | boolean>>({})
  const [result, setResult] = useState<McpCallResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const pinned = server.pinned_argument

  useEffect(() => {
    setValues({})
    setResult(null)
    setError(null)
  }, [server.id, tool.name])

  const buildArgs = () => {
    const args: Record<string, unknown> = {}
    for (const [name, schema] of Object.entries(props)) {
      if (name === pinned) continue
      const raw = values[name]
      if (raw === undefined || raw === '') continue
      const t = typeOf(schema)
      if (t === 'integer' || t === 'number') args[name] = Number(raw)
      else if (t === 'boolean') args[name] = raw === true
      else if (t === 'object' || t === 'array') args[name] = JSON.parse(String(raw))
      else args[name] = raw
    }
    return args
  }

  const call = async () => {
    setLoading(true)
    setError(null)
    setResult(null)
    try {
      const res = await api.callMcpTool(server.id, {
        tool: tool.name,
        arguments: buildArgs(),
        student_id: studentId,
        conversation_id: conversationId,
      })
      setResult(res)
      onCalled?.(res)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-4">
      <div>
        {tool.title && <div className="text-base font-bold">{tool.title}</div>}
        <div className={cx('font-mono', tool.title ? 'text-xs text-slate-500' : 'text-sm font-bold')} dir="ltr">
          {tool.name}
        </div>
        {tool.description && (
          <p className="mt-1 text-sm leading-7 text-slate-600 dark:text-slate-300" dir="auto">
            {tool.description}
          </p>
        )}
      </div>

      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault()
          call()
        }}
      >
        {Object.entries(props).map(([name, schema]) => {
          const s = baseSchema(schema)
          const t = typeOf(schema)
          const isPinned = name === pinned
          return (
            <label key={name} className="block space-y-1">
              <span className="flex items-center gap-1.5 text-xs font-semibold">
                <span className="font-mono" dir="ltr">
                  {name}
                </span>
                <Badge>{t}</Badge>
                {required.has(name) && <span className="text-rose-500">*</span>}
                {isPinned && (
                  <Badge tone="amber">
                    <Lock className="size-3" /> قفل روی شماره دانشجویی
                  </Badge>
                )}
              </span>
              {isPinned ? (
                <input className={cx(inputClass, 'opacity-70')} value={studentId || '— شماره دانشجویی را در بالای صفحه وارد کنید —'} disabled />
              ) : s.enum ? (
                <select
                  className={inputClass}
                  value={String(values[name] ?? '')}
                  onChange={(e) => setValues((v) => ({ ...v, [name]: e.target.value }))}
                >
                  <option value="">—</option>
                  {s.enum.map((opt) => (
                    <option key={String(opt)} value={String(opt)}>
                      {String(opt)}
                    </option>
                  ))}
                </select>
              ) : t === 'boolean' ? (
                <input
                  type="checkbox"
                  className="size-4"
                  checked={values[name] === true}
                  onChange={(e) => setValues((v) => ({ ...v, [name]: e.target.checked }))}
                />
              ) : t === 'object' || t === 'array' ? (
                <textarea
                  dir="ltr"
                  rows={3}
                  className={cx(inputClass, 'font-mono text-xs')}
                  placeholder={t === 'array' ? '[ ]' : '{ }'}
                  value={String(values[name] ?? '')}
                  onChange={(e) => setValues((v) => ({ ...v, [name]: e.target.value }))}
                />
              ) : (
                <input
                  dir="auto"
                  type={t === 'integer' || t === 'number' ? 'number' : 'text'}
                  className={inputClass}
                  required={required.has(name)}
                  value={String(values[name] ?? '')}
                  onChange={(e) => setValues((v) => ({ ...v, [name]: e.target.value }))}
                />
              )}
              {(schema.description || s.description) && (
                <span className="block text-[11px] text-slate-400">{schema.description || s.description}</span>
              )}
            </label>
          )
        })}
        {!Object.keys(props).length && <p className="text-xs text-slate-400">این ابزار ورودی ندارد.</p>}
        <Button type="submit" variant="primary" loading={loading}>
          <Play className="size-4" /> اجرای ابزار
        </Button>
      </form>

      {error && (
        <div className="flex items-start gap-2 rounded-lg bg-rose-50 p-3 text-sm text-rose-700 dark:bg-rose-950 dark:text-rose-300">
          <ShieldAlert className="mt-0.5 size-4 shrink-0" />
          <span dir="auto">{error}</span>
        </div>
      )}
      {result && <McpResultView result={result} />}
    </div>
  )
}

export function McpResultView({ result }: { result: Pick<McpCallResult, 'is_error' | 'content' | 'notes' | 'arguments'> }) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={result.is_error ? 'rose' : 'emerald'}>{result.is_error ? 'خطای ابزار' : 'موفق'}</Badge>
        <span className="font-mono text-[11px] text-slate-400" dir="ltr">
          args: {JSON.stringify(result.arguments)}
        </span>
      </div>
      {result.notes.map((n) => (
        <div key={n} className="rounded-md bg-amber-50 px-2 py-1 text-xs text-amber-800 dark:bg-amber-950 dark:text-amber-300" dir="ltr">
          ⚠ {n}
        </div>
      ))}
      {result.content.map((c, i) =>
        c.type === 'json' || c.type === 'text' ? <DataView key={i} value={c.value} /> : <JsonView key={i} value={c.value} />,
      )}
    </div>
  )
}
