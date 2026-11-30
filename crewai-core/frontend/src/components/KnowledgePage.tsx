/**
 * Knowledge base (RAG) page: status, indexed documents and a search
 * playground that shows every stage of the retrieval pipeline.
 */
import { BookOpen, Database, Eye, FileText, RefreshCw, Search, Trash2, Upload } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { OcrMode, RagDocument, RagMode, RagSearchResponse, RagStatus, UploadConfig } from '../lib/types'
import { DocumentPreviewModal } from './DocumentPreview'
import { MODE_TITLE, RagPipeline, RagResultList } from './RagResults'
import { Badge, Button, cx, IconButton, inputClass, Spinner } from './ui'
import { DOMAINS, METHOD_LABEL, UploadPanel } from './UploadPanel'

const EXAMPLES = [
  'پولمو پس میدین؟ دو هفته پیش خریدم و یه کم دیدم',
  'كارمزد بانكي در بازگشت وجه چقدر است؟',
  'خطای ٥٠٤ موقع آپلود تمرین',
  'گواهیمو ندادن با اینکه دوره رو تموم کردم',
  'دوره های قسطی و بازگشت اقساط',
  'ERR_CONNECTION_TIMED_OUT',
]

export function KnowledgePage() {
  const [status, setStatus] = useState<RagStatus | null>(null)
  const [docs, setDocs] = useState<RagDocument[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [ingesting, setIngesting] = useState(false)
  const [ingestReport, setIngestReport] = useState<Record<string, any> | null>(null)

  const [query, setQuery] = useState(EXAMPLES[0])
  const [mode, setMode] = useState<RagMode>('hybrid')
  const [rerank, setRerank] = useState(true)
  const [expand, setExpand] = useState(true)
  const [domains, setDomains] = useState<string[]>([])
  const [searching, setSearching] = useState(false)
  const [response, setResponse] = useState<RagSearchResponse | null>(null)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [previewDoc, setPreviewDoc] = useState<RagDocument | null>(null)
  const [uploadConfig, setUploadConfig] = useState<UploadConfig | null>(null)
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const [jobsKey, setJobsKey] = useState(0)

  useEffect(() => {
    api.uploadConfig().then(setUploadConfig).catch(() => {})
  }, [])

  const load = useCallback(async () => {
    try {
      const s = await api.ragStatus()
      setStatus(s)
      if (s.enabled && !s.error) setDocs(await api.ragDocuments())
      setLoadError(null)
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  // The server indexes documents and loads the reranker in the background.
  useEffect(() => {
    if (!status || (status.ready && status.reranker?.loaded !== false)) return
    const t = setTimeout(load, 3000)
    return () => clearTimeout(t)
  }, [status, load])

  const search = async (q = query) => {
    if (!q.trim()) return
    setSearching(true)
    setSearchError(null)
    try {
      setResponse(
        await api.ragSearch({ query: q, mode, rerank, expand: mode === 'keyword' ? false : expand, domains: domains.length ? domains : undefined }),
      )
    } catch (e) {
      setSearchError(e instanceof Error ? e.message : String(e))
    } finally {
      setSearching(false)
    }
  }

  const remove = async (docId: string) => {
    setConfirmDelete(null)
    try {
      await api.deleteDocument(docId)
      await load()
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e))
    }
  }

  const reprocess = async (docId: string, ocr?: OcrMode) => {
    await api.reprocessDocument(docId, ocr)
    setJobsKey((k) => k + 1) // remount the upload panel so it picks up the new job
  }

  const reindex = async (force: boolean) => {
    setIngesting(true)
    try {
      setIngestReport(await api.ragIngest(force))
      await load()
    } catch (e) {
      setIngestReport({ error: e instanceof Error ? e.message : String(e) })
    } finally {
      setIngesting(false)
    }
  }

  return (
    <div className="space-y-5">
      <p className="max-w-3xl text-sm leading-7 text-slate-500">
        پایگاه دانش اسناد فارسی و انگلیسی آکادمی را برای agentها جستجو می‌کند: نرمال‌سازی فارسی (ی/ک عربی، ارقام، نیم‌فاصله)، جستجوی{' '}
        <b>معنایی</b> (embedding) و <b>کلیدواژه‌ای</b> (BM25 فارسی)، ادغام RRF و <b>rerank</b> با یک cross-encoder چندزبانه. همین جستجو در
        مراحل Flow و ابزار <code className="font-mono">search_knowledge_base</code> agentها اجرا می‌شود.
      </p>

      {loadError && <p className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700 dark:bg-rose-950 dark:text-rose-300">{loadError}</p>}

      {/* status */}
      {status && <StatusCard status={status} />}

      {/* playground */}
      <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <h2 className="flex items-center gap-2 text-sm font-bold">
          <Search className="size-4 text-teal-600" /> زمین آزمایش جستجو
        </h2>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            search()
          }}
          className="flex flex-col gap-2 sm:flex-row"
        >
          <input dir="auto" value={query} onChange={(e) => setQuery(e.target.value)} className={cx(inputClass, 'flex-1')} placeholder="پرسش…" />
          <Button variant="primary" loading={searching} type="submit">
            جستجو
          </Button>
        </form>
        <div className="flex flex-wrap gap-1.5">
          {EXAMPLES.map((ex) => (
            <button
              key={ex}
              type="button"
              dir="auto"
              onClick={() => {
                setQuery(ex)
                search(ex)
              }}
              className="rounded-full border border-slate-200 px-2.5 py-1 text-[11.5px] text-slate-600 hover:border-teal-400 hover:text-teal-700 dark:border-slate-700 dark:text-slate-300"
            >
              {ex}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
          <div className="inline-flex overflow-hidden rounded-lg border border-slate-200 dark:border-slate-700" role="radiogroup" aria-label="حالت جستجو">
            {(['hybrid', 'semantic', 'keyword'] as RagMode[]).map((m) => (
              <button
                key={m}
                type="button"
                role="radio"
                aria-checked={mode === m}
                onClick={() => setMode(m)}
                className={cx(
                  'px-3 py-1.5 transition',
                  mode === m ? 'bg-teal-600 text-white' : 'text-slate-600 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800',
                )}
              >
                {MODE_TITLE[m]}
              </button>
            ))}
          </div>
          <Toggle checked={rerank} onChange={setRerank} label="Rerank" />
          <Toggle checked={expand && mode !== 'keyword'} disabled={mode === 'keyword'} onChange={setExpand} label="گسترش پرسش" />
          <div className="flex flex-wrap items-center gap-1">
            <span className="text-slate-500">دامنه:</span>
            {DOMAINS.map((d) => (
              <button
                key={d.key}
                type="button"
                onClick={() => setDomains((cur) => (cur.includes(d.key) ? cur.filter((x) => x !== d.key) : [...cur, d.key]))}
                className={cx(
                  'rounded-full border px-2 py-0.5 transition',
                  domains.includes(d.key)
                    ? 'border-teal-500 bg-teal-50 text-teal-800 dark:bg-teal-950 dark:text-teal-300'
                    : 'border-slate-200 text-slate-500 dark:border-slate-700',
                )}
              >
                {d.label}
              </button>
            ))}
            {!domains.length && <span className="text-slate-400">(همه)</span>}
          </div>
        </div>

        {searchError && <p className="rounded-lg bg-rose-50 p-2.5 text-sm text-rose-700 dark:bg-rose-950 dark:text-rose-300">{searchError}</p>}
        {searching && !response && (
          <p className="flex items-center gap-2 text-xs text-slate-500">
            <Spinner /> در حال جستجو… (اولین rerank ممکن است چند ثانیه طول بکشد)
          </p>
        )}
        {response && (
          <div className={cx('grid gap-4 lg:grid-cols-2', searching && 'opacity-60')}>
            <div className="space-y-2">
              <h3 className="text-xs font-bold text-slate-600 dark:text-slate-300">گزیده‌های نهایی ({response.results.length})</h3>
              <RagResultList results={response.results} />
            </div>
            <div className="space-y-2">
              <h3 className="text-xs font-bold text-slate-600 dark:text-slate-300">مراحل پایپ‌لاین</h3>
              <RagPipeline d={response.diagnostics} />
            </div>
          </div>
        )}
      </section>

      {/* upload */}
      <UploadPanel key={jobsKey} onIndexed={load} />

      {/* documents */}
      <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="flex flex-1 items-center gap-2 text-sm font-bold">
            <FileText className="size-4 text-teal-600" /> اسناد ایندکس‌شده ({docs.length})
          </h2>
          <Button size="sm" onClick={() => reindex(false)} loading={ingesting}>
            <RefreshCw className="size-3.5" /> ایندکس اسناد جدید/تغییرکرده
          </Button>
          <Button size="sm" variant="ghost" onClick={() => reindex(true)} disabled={ingesting}>
            ایندکس کامل دوباره
          </Button>
        </div>
        {ingestReport && <IngestSummary report={ingestReport} />}
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-slate-500">
              <tr className="border-b border-slate-200 dark:border-slate-800">
                <th className="px-2 py-2 text-start font-medium">سند</th>
                <th className="px-2 py-2 text-start font-medium">استخراج</th>
                <th className="px-2 py-2 text-start font-medium">دامنه</th>
                <th className="px-2 py-2 font-medium">قطعه‌ها</th>
                <th className="px-2 py-2 font-medium">صفحه</th>
                <th className="px-2 py-2 text-start font-medium">فایل</th>
                <th className="px-2 py-2 font-medium" />
              </tr>
            </thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.doc_id} className="border-b border-slate-100 dark:border-slate-800">
                  <td className="px-2 py-2 font-medium" dir="auto">
                    {d.title}
                    {d.uploaded && (
                      <Badge tone="indigo" className="ms-2">
                        <Upload className="size-3" /> بارگذاری‌شده
                      </Badge>
                    )}
                    {!d.indexed && <Badge tone="amber" className="ms-2">ایندکس نشده</Badge>}
                  </td>
                  <td className="px-2 py-2">
                    <div className="flex flex-wrap gap-1">
                      {d.extraction ? (
                        <>
                          {Object.entries(d.extraction.methods).map(([m, n]) => (
                            <Badge key={m} tone={m.includes('ocr') ? 'violet' : m === 'empty' ? 'rose' : 'slate'}>
                              {METHOD_LABEL[m] ?? m}
                              {d.extraction!.pages > 1 ? ` ×${n}` : ''}
                            </Badge>
                          ))}
                          {d.extraction.score !== null && (
                            <Badge tone={d.extraction.score >= 0.8 ? 'emerald' : d.extraction.score >= 0.45 ? 'amber' : 'rose'}>
                              {d.extraction.score}
                            </Badge>
                          )}
                        </>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </div>
                  </td>
                  <td className="px-2 py-2">
                    <div className="flex flex-wrap gap-1">
                      {d.domain.map((x) => (
                        <Badge key={x} tone="sky">
                          {DOMAINS.find((y) => y.key === x)?.label ?? x}
                        </Badge>
                      ))}
                    </div>
                  </td>
                  <td className="px-2 py-2 text-center font-mono">{d.chunks}</td>
                  <td className="px-2 py-2 text-center font-mono">{d.pages ?? '—'}</td>
                  <td className="max-w-56 truncate px-2 py-2 font-mono text-[11px] text-slate-500" dir="auto" title={d.doc_id}>
                    {d.original_name ?? d.doc_id}
                  </td>
                  <td className="px-2 py-2">
                    <div className="flex items-center justify-end gap-0.5">
                      <IconButton title="پیش‌نمایش متن استخراج‌شده" onClick={() => setPreviewDoc(d)}>
                        <Eye className="size-4" />
                      </IconButton>
                      {d.uploaded &&
                        (confirmDelete === d.doc_id ? (
                          <>
                            <Button size="sm" variant="danger" onClick={() => remove(d.doc_id)}>
                              حذف شود
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(null)}>
                              انصراف
                            </Button>
                          </>
                        ) : (
                          <IconButton title="حذف سند" onClick={() => setConfirmDelete(d.doc_id)}>
                            <Trash2 className="size-4 text-rose-500" />
                          </IconButton>
                        ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <DocumentPreviewModal doc={previewDoc} config={uploadConfig} onClose={() => setPreviewDoc(null)} onReprocess={reprocess} />
    </div>
  )
}

function StatusCard({ status: s }: { status: RagStatus }) {
  if (!s.enabled) return <p className="text-sm text-slate-500">RAG غیرفعال است (RAG_ENABLED=false).</p>
  const error = s.error || s.startup_error
  return (
    <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <Stat icon={<Database className="size-4" />} label="دیتابیس برداری">
        <span className="font-mono">{s.backend ?? '—'}</span>
        <span className="block truncate text-[11px] font-normal text-slate-500" dir="ltr" title={s.location}>
          {s.app_env} · {s.collection}
        </span>
      </Stat>
      <Stat icon={<BookOpen className="size-4" />} label="قطعه‌های ایندکس‌شده">
        {s.chunks ?? '—'}
        <span className="block text-[11px] font-normal text-slate-500">
          {s.ready ? 'آماده' : error ? 'خطا' : 'در حال ایندکس…'}
        </span>
      </Stat>
      <Stat icon={<Search className="size-4" />} label="Embedding (معنایی)">
        <span className="font-mono text-xs">{s.embedding?.model}</span>
        <span className="block text-[11px] font-normal text-slate-500">
          {MODE_TITLE[s.search_mode ?? 'hybrid']} · گسترش پرسش {s.query_expansion ? 'روشن' : 'خاموش'}
        </span>
      </Stat>
      <Stat icon={<RefreshCw className="size-4" />} label="Reranker">
        <span className="font-mono text-xs">{s.reranker?.model}</span>
        <span className="block text-[11px] font-normal text-slate-500">
          {s.reranker?.loaded === false ? 'در حال بارگذاری مدل…' : s.reranker?.error ? `خطا: ${s.reranker.error}` : 'آماده'} · آستانه {s.min_score}
        </span>
      </Stat>
      {error && (
        <p className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700 sm:col-span-2 lg:col-span-4 dark:bg-rose-950 dark:text-rose-300">{error}</p>
      )}
    </section>
  )
}

function Stat({ icon, label, children }: { icon: React.ReactNode; label: string; children: React.ReactNode }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-1 flex items-center gap-1.5 text-[11px] text-slate-500">
        <span className="text-teal-600">{icon}</span>
        {label}
      </div>
      <div className="text-sm font-bold">{children}</div>
    </div>
  )
}

function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <label className={cx('inline-flex items-center gap-1.5', disabled ? 'opacity-40' : 'cursor-pointer')}>
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="accent-teal-600" />
      {label}
    </label>
  )
}

function IngestSummary({ report }: { report: Record<string, any> }) {
  if (report.error) return <p className="rounded-lg bg-rose-50 p-2.5 text-xs text-rose-700 dark:bg-rose-950 dark:text-rose-300">{report.error}</p>
  return (
    <div className="flex flex-wrap gap-1 text-xs">
      <Badge tone="emerald">ایندکس‌شده: {report.indexed?.length ?? 0}</Badge>
      <Badge>بدون تغییر: {report.skipped?.length ?? 0}</Badge>
      <Badge tone="amber">حذف‌شده: {report.removed?.length ?? 0}</Badge>
      {report.errors?.length ? <Badge tone="rose">خطا: {report.errors.length}</Badge> : null}
      <Badge>درخواست embedding: {report.embedding_requests}</Badge>
      <Badge>{report.seconds}s</Badge>
    </div>
  )
}
