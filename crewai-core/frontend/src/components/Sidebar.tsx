import { BookOpen, Check, MessageSquare, Moon, Pencil, Plug, Plus, Search, Sun, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import type { ConversationSummary, Health } from '../lib/types'
import { cx, IconButton, timeAgo } from './ui'

export function Sidebar({
  conversations,
  activeId,
  view,
  health,
  dark,
  onToggleDark,
  onNew,
  onOpen,
  onRename,
  onDelete,
  onOpenMcp,
  onOpenKb,
}: {
  conversations: ConversationSummary[]
  activeId: string | null
  view: 'chat' | 'mcp' | 'kb'
  health?: Health | null
  dark: boolean
  onToggleDark: () => void
  onNew: () => void
  onOpen: (id: string) => void
  onRename: (id: string, title: string) => void
  onDelete: (id: string) => void
  onOpenMcp: () => void
  onOpenKb: () => void
}) {
  const [query, setQuery] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [title, setTitle] = useState('')
  const filtered = conversations.filter((c) => c.title.toLowerCase().includes(query.toLowerCase()))

  return (
    <nav className="flex h-full flex-col bg-slate-100/70 dark:bg-slate-900/60">
      <div className="flex items-center gap-2 px-4 pt-4 pb-3">
        <div className="flex size-9 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow">
          <MessageSquare className="size-4" />
        </div>
        <div className="min-w-0">
          <div className="text-sm font-extrabold">پشتیبانی CrewAI</div>
          <div className="text-[11px] text-slate-500">فنی · حقوقی · مالی · منابع انسانی</div>
        </div>
      </div>

      <div className="space-y-1 px-3">
        <button
          onClick={onNew}
          className="flex w-full items-center gap-2 rounded-xl bg-indigo-600 px-3 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-500"
        >
          <Plus className="size-4" /> گفتگوی جدید
        </button>
        <button
          onClick={onOpenMcp}
          className={cx(
            'flex w-full items-center gap-2 rounded-xl px-3 py-2 text-sm transition',
            view === 'mcp' ? 'bg-white font-semibold shadow-sm dark:bg-slate-800' : 'hover:bg-white/70 dark:hover:bg-slate-800/60',
          )}
        >
          <Plug className="size-4 text-emerald-500" /> سرورها و ابزارهای MCP
        </button>
        <button
          onClick={onOpenKb}
          className={cx(
            'flex w-full items-center gap-2 rounded-xl px-3 py-2 text-sm transition',
            view === 'kb' ? 'bg-white font-semibold shadow-sm dark:bg-slate-800' : 'hover:bg-white/70 dark:hover:bg-slate-800/60',
          )}
        >
          <BookOpen className="size-4 text-teal-500" /> پایگاه دانش (RAG)
        </button>
      </div>

      <div className="relative mx-3 mt-4">
        <Search className="pointer-events-none absolute start-2.5 top-2.5 size-4 text-slate-400" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="جستجو در گفتگوها"
          className="w-full rounded-lg border border-transparent bg-white py-2 ps-8 pe-2 text-sm outline-none focus:border-indigo-300 dark:bg-slate-800"
        />
      </div>

      <div className="mt-2 min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-2">
        {filtered.length === 0 && <p className="p-4 text-center text-xs text-slate-400">گفتگویی وجود ندارد.</p>}
        {filtered.map((c) => (
          <div
            key={c.id}
            onClick={() => editing !== c.id && onOpen(c.id)}
            className={cx(
              'group flex cursor-pointer items-center gap-1 rounded-lg px-2.5 py-2 transition',
              view === 'chat' && c.id === activeId ? 'bg-white shadow-sm dark:bg-slate-800' : 'hover:bg-white/70 dark:hover:bg-slate-800/50',
            )}
          >
            {editing === c.id ? (
              <form
                className="flex flex-1 items-center gap-1"
                onSubmit={(e) => {
                  e.preventDefault()
                  onRename(c.id, title.trim() || c.title)
                  setEditing(null)
                }}
              >
                <input
                  autoFocus
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className="min-w-0 flex-1 rounded border border-indigo-300 bg-white px-1.5 py-0.5 text-sm outline-none dark:bg-slate-900"
                />
                <IconButton title="ذخیره" type="submit" className="size-6">
                  <Check className="size-3.5" />
                </IconButton>
                <IconButton title="انصراف" type="button" className="size-6" onClick={() => setEditing(null)}>
                  <X className="size-3.5" />
                </IconButton>
              </form>
            ) : (
              <>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13px]" dir="auto">
                    {c.title}
                  </div>
                  <div className="text-[10.5px] text-slate-400">
                    {timeAgo(c.updated_at)}
                    {c.student_id && ` · دانشجو ${c.student_id}`}
                  </div>
                </div>
                <div className="hidden items-center group-hover:flex">
                  <IconButton
                    title="تغییر نام"
                    className="size-6"
                    onClick={(e) => {
                      e.stopPropagation()
                      setTitle(c.title)
                      setEditing(c.id)
                    }}
                  >
                    <Pencil className="size-3.5" />
                  </IconButton>
                  <IconButton
                    title="حذف"
                    className="size-6 hover:text-rose-600"
                    onClick={(e) => {
                      e.stopPropagation()
                      if (confirm('این گفتگو حذف شود؟')) onDelete(c.id)
                    }}
                  >
                    <Trash2 className="size-3.5" />
                  </IconButton>
                </div>
              </>
            )}
          </div>
        ))}
      </div>

      <div className="flex items-center gap-2 border-t border-slate-200 px-3 py-2.5 text-[11px] text-slate-500 dark:border-slate-800">
        <span
          className={cx('size-2 rounded-full', health?.status === 'ok' ? 'bg-emerald-500' : health === null ? 'bg-rose-500' : 'bg-slate-300')}
        />
        <div className="min-w-0 flex-1 truncate" dir="ltr">
          {health
            ? `${health.model} · MCP: ${health.mcp_hub ? `${health.mcp_hub.name} (${health.mcp_hub.url})` : health.finance_mcp}`
            : health === null
              ? 'backend unreachable'
              : '…'}
        </div>
        <IconButton title={dark ? 'حالت روشن' : 'حالت تیره'} onClick={onToggleDark} className="size-7">
          {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
        </IconButton>
      </div>
    </nav>
  )
}
