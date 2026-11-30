import { EyeOff, Plug, Plus, RefreshCw, Server, ShieldCheck, Trash2, Wrench } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { McpCallResult, McpServer, McpToolList } from '../lib/types'
import { McpToolRunner } from './McpToolRunner'
import { Badge, Button, cx, EmptyHint, IconButton, inputClass, Modal, Spinner } from './ui'

export function McpBrowser({
  studentId,
  conversationId,
  onCalled,
  compact,
}: {
  studentId: string
  conversationId?: string | null
  onCalled?: (r: McpCallResult) => void
  compact?: boolean
}) {
  const [servers, setServers] = useState<McpServer[]>([])
  const [allowStdio, setAllowStdio] = useState(false)
  const [serverId, setServerId] = useState<string | null>(null)
  const [tools, setTools] = useState<McpToolList | null>(null)
  const [toolName, setToolName] = useState<string | null>(null)
  const [loadingTools, setLoadingTools] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)

  const loadServers = useCallback(async () => {
    const res = await api.mcpServers()
    setServers(res.servers)
    setAllowStdio(res.allow_stdio)
    setServerId((id) => id ?? res.servers[0]?.id ?? null)
  }, [])

  useEffect(() => {
    loadServers().catch((e) => setError(String(e.message ?? e)))
  }, [loadServers])

  const loadTools = useCallback(async (id: string) => {
    setLoadingTools(true)
    setError(null)
    setTools(null)
    setToolName(null)
    try {
      const res = await api.mcpTools(id)
      setTools(res)
      setToolName(res.tools[0]?.name ?? null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoadingTools(false)
    }
  }, [])

  useEffect(() => {
    if (serverId) loadTools(serverId)
  }, [serverId, loadTools])

  const server = servers.find((s) => s.id === serverId)
  const tool = tools?.tools.find((t) => t.name === toolName)

  return (
    <div className={cx('grid gap-4', compact ? 'md:grid-cols-[220px_1fr]' : 'lg:grid-cols-[300px_1fr]')}>
      {/* servers + tools */}
      <div className="space-y-4">
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-1.5 text-xs font-bold text-slate-500">
              <Server className="size-3.5" /> سرورهای MCP
            </h3>
            <Button size="sm" variant="ghost" onClick={() => setAdding(true)}>
              <Plus className="size-3.5" /> افزودن
            </Button>
          </div>
          {servers.map((s) => (
            <button
              key={s.id}
              onClick={() => setServerId(s.id)}
              className={cx(
                'w-full rounded-xl border p-3 text-start transition',
                s.id === serverId
                  ? 'border-indigo-400 bg-indigo-50/60 dark:border-indigo-600 dark:bg-indigo-950/40'
                  : 'border-slate-200 hover:border-slate-300 dark:border-slate-800 dark:hover:border-slate-700',
              )}
            >
              <div className="flex items-center gap-2">
                <Plug className="size-4 text-emerald-500" />
                <span className="flex-1 truncate font-mono text-[13px] font-semibold" dir="ltr">
                  {s.name}
                </span>
                <Badge>{s.transport}</Badge>
              </div>
              {!compact && (
                <>
                  {s.description && <p className="mt-1.5 text-xs leading-6 text-slate-500">{s.description}</p>}
                  <div className="mt-1.5 truncate font-mono text-[10.5px] text-slate-400" dir="ltr">
                    {s.location ?? s.url ?? `${s.command} ${(s.args ?? []).join(' ')}`}
                  </div>
                  {s.builtin && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      <Badge tone="emerald">built-in</Badge>
                      {s.hub && (
                        <Badge tone="violet">
                          <span dir="ltr">
                            {s.hub} › {s.service}
                          </span>
                        </Badge>
                      )}
                      {s.used_by?.map((a) => (
                        <Badge key={a} tone="amber">
                          agent: {a}
                        </Badge>
                      ))}
                    </div>
                  )}
                </>
              )}
            </button>
          ))}
        </section>

        <section className="space-y-1.5">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-1.5 text-xs font-bold text-slate-500">
              <Wrench className="size-3.5" /> ابزارها
            </h3>
            {serverId && (
              <IconButton title="اتصال مجدد" onClick={() => loadTools(serverId)}>
                <RefreshCw className={cx('size-3.5', loadingTools && 'animate-spin')} />
              </IconButton>
            )}
          </div>
          {loadingTools && (
            <div className="flex items-center gap-2 p-2 text-xs text-slate-400">
              <Spinner /> اتصال به سرور و دریافت لیست ابزارها…
            </div>
          )}
          {tools?.tools.map((t) => (
            <button
              key={t.name}
              onClick={() => setToolName(t.name)}
              className={cx(
                'block w-full rounded-lg px-2.5 py-1.5 text-start text-xs transition',
                t.name === toolName
                  ? 'bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900'
                  : 'hover:bg-slate-100 dark:hover:bg-slate-800',
              )}
              title={t.name}
            >
              {t.title && <div className="truncate font-semibold">{t.title}</div>}
              <div className={cx('truncate font-mono', t.title && 'text-[10.5px] opacity-60')} dir="ltr">
                {server?.service ? t.name.replace(`${server.service}__`, '') : t.name}
              </div>
            </button>
          ))}
          {!!tools?.hidden_tools.length && (
            <div className="flex items-start gap-1.5 rounded-lg bg-amber-50 p-2 text-[11px] leading-5 text-amber-800 dark:bg-amber-950 dark:text-amber-300">
              <EyeOff className="mt-0.5 size-3.5 shrink-0" />
              <span>
                مخفی طبق سیاست امنیتی (فقط ابزارهایی که agent هم اجازه دارد نمایش داده می‌شوند):{' '}
                <span className="font-mono" dir="ltr">
                  {tools.hidden_tools.join(', ')}
                </span>
              </span>
            </div>
          )}
          {server && !server.builtin && (
            <Button
              size="sm"
              variant="ghost"
              className="text-rose-600"
              onClick={async () => {
                if (!confirm(`سرور ${server.name} حذف شود؟`)) return
                await api.removeMcpServer(server.id)
                setServerId(null)
                await loadServers()
              }}
            >
              <Trash2 className="size-3.5" /> حذف سرور
            </Button>
          )}
        </section>
      </div>

      {/* runner */}
      <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        {error ? (
          <div className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700 dark:bg-rose-950 dark:text-rose-300" dir="auto">
            اتصال به سرور MCP ناموفق بود: {error}
          </div>
        ) : server && tool ? (
          <>
            {server.pinned_argument && (
              <div className="mb-4 flex items-start gap-2 rounded-lg bg-emerald-50 p-2.5 text-xs leading-6 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                <ShieldCheck className="mt-0.5 size-4 shrink-0" />
                همان محافظ agent مالی: آرگومان <code className="font-mono">{server.pinned_argument}</code> همیشه با شماره
                دانشجویی شما ({studentId || 'وارد نشده'}) جایگزین می‌شود.
              </div>
            )}
            <McpToolRunner server={server} tool={tool} studentId={studentId} conversationId={conversationId} onCalled={onCalled} />
          </>
        ) : (
          <EmptyHint icon={<Wrench className="size-6" />}>یک ابزار را انتخاب کنید.</EmptyHint>
        )}
      </div>

      <AddServerDialog
        open={adding}
        allowStdio={allowStdio}
        onClose={() => setAdding(false)}
        onAdded={async (s) => {
          setAdding(false)
          await loadServers()
          setServerId(s.id)
        }}
      />
    </div>
  )
}

function AddServerDialog({
  open,
  allowStdio,
  onClose,
  onAdded,
}: {
  open: boolean
  allowStdio: boolean
  onClose: () => void
  onAdded: (s: McpServer) => void
}) {
  const [form, setForm] = useState({ name: '', transport: 'http', url: '', token: '', command: '', args: '', description: '' })
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const submit = async () => {
    setSaving(true)
    setError(null)
    try {
      const body: Record<string, unknown> = { name: form.name, transport: form.transport, description: form.description }
      if (form.transport === 'stdio') {
        body.command = form.command
        body.args = form.args.trim() ? form.args.trim().split(/\s+/) : []
      } else {
        body.url = form.url
        if (form.token) body.headers = { Authorization: `Bearer ${form.token}` }
      }
      onAdded(await api.addMcpServer(body))
      setForm({ name: '', transport: 'http', url: '', token: '', command: '', args: '', description: '' })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="افزودن سرور MCP">
      <div className="space-y-3">
        <label className="block space-y-1">
          <span className="text-xs font-semibold">نام</span>
          <input className={inputClass} dir="ltr" value={form.name} onChange={set('name')} placeholder="my-server" />
        </label>
        <label className="block space-y-1">
          <span className="text-xs font-semibold">توضیح</span>
          <input className={inputClass} value={form.description} onChange={set('description')} />
        </label>
        <label className="block space-y-1">
          <span className="text-xs font-semibold">نوع اتصال</span>
          <select className={inputClass} value={form.transport} onChange={set('transport')}>
            <option value="http">Streamable HTTP</option>
            <option value="sse">SSE</option>
            <option value="stdio" disabled={!allowStdio}>
              stdio {allowStdio ? '' : '(غیرفعال - MCP_ALLOW_STDIO)'}
            </option>
          </select>
        </label>
        {form.transport === 'stdio' ? (
          <>
            <label className="block space-y-1">
              <span className="text-xs font-semibold">دستور</span>
              <input className={inputClass} dir="ltr" value={form.command} onChange={set('command')} placeholder="npx" />
            </label>
            <label className="block space-y-1">
              <span className="text-xs font-semibold">آرگومان‌ها (با فاصله)</span>
              <input className={inputClass} dir="ltr" value={form.args} onChange={set('args')} placeholder="-y @modelcontextprotocol/server-everything" />
            </label>
          </>
        ) : (
          <>
            <label className="block space-y-1">
              <span className="text-xs font-semibold">آدرس</span>
              <input className={inputClass} dir="ltr" value={form.url} onChange={set('url')} placeholder="http://localhost:8001/mcp" />
            </label>
            <label className="block space-y-1">
              <span className="text-xs font-semibold">توکن (اختیاری - به صورت Bearer)</span>
              <input className={inputClass} dir="ltr" type="password" value={form.token} onChange={set('token')} />
            </label>
          </>
        )}
        {error && <div className="rounded-lg bg-rose-50 p-2 text-xs text-rose-700 dark:bg-rose-950 dark:text-rose-300">{error}</div>}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>انصراف</Button>
          <Button variant="primary" loading={saving} onClick={submit}>
            ذخیره
          </Button>
        </div>
      </div>
    </Modal>
  )
}
