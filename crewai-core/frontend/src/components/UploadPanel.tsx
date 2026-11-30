/**
 * Upload documents to the knowledge base (docs/rag-upload-design.md, 4-2):
 * drag & drop, domains, OCR engine, and the progress of every background job.
 */
import { AlertTriangle, CheckCircle2, CloudUpload, FileUp, Globe, Loader2, ShieldAlert, ShieldCheck, XCircle } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import type { OcrMode, UploadConfig, UploadJob } from '../lib/types'
import { Badge, Button, cx, inputClass } from './ui'

export const DOMAINS: { key: string; label: string }[] = [
  { key: 'platform', label: 'پلتفرم' },
  { key: 'database', label: 'پایگاه داده' },
  { key: 'network', label: 'شبکه' },
  { key: 'policy', label: 'آیین‌نامه‌ها' },
]

const FORMATS = [
  { label: 'PDF', note: 'متنی، اسکن‌شده، خروجی Word' },
  { label: 'Word', note: '.docx' },
  { label: 'Excel', note: '.xlsx، .csv' },
  { label: 'تصویر', note: 'jpg، png، tiff' },
]

const STATUS: Record<UploadJob['status'], { label: string; tone: 'slate' | 'sky' | 'violet' | 'amber' | 'emerald' | 'rose' }> = {
  queued: { label: 'در صف', tone: 'slate' },
  extracting: { label: 'استخراج متن', tone: 'sky' },
  ocr: { label: 'OCR', tone: 'violet' },
  indexing: { label: 'ایندکس', tone: 'amber' },
  done: { label: 'انجام شد', tone: 'emerald' },
  failed: { label: 'خطا', tone: 'rose' },
}

const ACTIVE = new Set(['queued', 'extracting', 'ocr', 'indexing'])

export function UploadPanel({ onIndexed }: { onIndexed: () => void }) {
  const [config, setConfig] = useState<UploadConfig | null>(null)
  const [files, setFiles] = useState<File[]>([])
  const [domains, setDomains] = useState<string[]>(['policy'])
  const [title, setTitle] = useState('')
  const [ocr, setOcr] = useState<OcrMode>('auto')
  const [dragging, setDragging] = useState(false)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [jobs, setJobs] = useState<UploadJob[]>([])
  const input = useRef<HTMLInputElement>(null)
  const finished = useRef(new Set<string>())

  useEffect(() => {
    api.uploadConfig().then(setConfig).catch(() => {})
    api
      .uploadJobs()
      .then((j) => {
        j.filter((x) => !ACTIVE.has(x.status)).forEach((x) => finished.current.add(x.id))
        setJobs(j)
      })
      .catch(() => {})
  }, [])

  // Poll while a job is running; reload the document list when one finishes.
  const running = jobs.some((j) => ACTIVE.has(j.status))
  useEffect(() => {
    if (!running) return
    const t = setInterval(async () => {
      try {
        const next = await api.uploadJobs()
        setJobs(next)
        let changed = false
        for (const j of next)
          if (!ACTIVE.has(j.status) && !finished.current.has(j.id)) {
            finished.current.add(j.id)
            changed = true
          }
        if (changed) onIndexed()
      } catch {
        /* server restarting */
      }
    }, 1500)
    return () => clearInterval(t)
  }, [running, onIndexed])

  const accept = config?.types.map((t) => `.${t}`).join(',')

  const pick = (list: FileList | null) => {
    if (!list) return
    setError(null)
    const maxBytes = (config?.max_mb ?? 50) * 1024 * 1024
    const ok: File[] = []
    for (const f of Array.from(list)) {
      const ext = f.name.split('.').pop()?.toLowerCase() ?? ''
      if (config && !config.types.includes(ext)) {
        setError(`نوع فایل «${f.name}» پشتیبانی نمی‌شود.`)
        continue
      }
      if (f.size > maxBytes) {
        setError(`حجم «${f.name}» بیش از ${config?.max_mb} مگابایت است.`)
        continue
      }
      ok.push(f)
    }
    setFiles((cur) => [...cur, ...ok])
  }

  const upload = async () => {
    if (!files.length || !domains.length) return
    setSending(true)
    setError(null)
    const started: UploadJob[] = []
    for (const f of files) {
      try {
        started.push(await api.uploadDocument(f, domains, files.length === 1 ? title : '', ocr))
      } catch (e) {
        setError(`${f.name}: ${e instanceof Error ? e.message : String(e)}`)
      }
    }
    setJobs((cur) => [...started, ...cur.filter((j) => !started.some((s) => s.id === j.id))])
    setFiles([])
    setTitle('')
    setSending(false)
  }

  // Web page -> knowledge base. The server fetches it (SSRF-safe), keeps only the
  // visible text and scans the hidden parts and every chunk for indirect prompt injection.
  const [url, setUrl] = useState('')
  const [urlSending, setUrlSending] = useState(false)
  const addUrl = async () => {
    if (!/^https?:\/\//i.test(url.trim()) || !domains.length) return
    setUrlSending(true)
    setError(null)
    try {
      const job = await api.addDocumentUrl(url.trim(), domains, '')
      setJobs((cur) => [job, ...cur])
      setUrl('')
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setUrlSending(false)
    }
  }

  return (
    <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <h2 className="flex items-center gap-2 text-sm font-bold">
        <CloudUpload className="size-4 text-teal-600" /> بارگذاری سند
      </h2>

      <div
        role="button"
        tabIndex={0}
        onClick={() => input.current?.click()}
        onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          pick(e.dataTransfer.files)
        }}
        className={cx(
          'flex cursor-pointer flex-col items-center gap-2 rounded-xl border-2 border-dashed p-6 text-center transition',
          dragging ? 'border-teal-500 bg-teal-50 dark:bg-teal-950/40' : 'border-slate-300 hover:border-teal-400 dark:border-slate-700',
        )}
      >
        <FileUp className="size-7 text-teal-600" />
        <p className="text-sm font-medium">فایل‌ها را اینجا رها کنید یا برای انتخاب کلیک کنید</p>
        <div className="flex flex-wrap justify-center gap-1.5 text-[11px] text-slate-500">
          {FORMATS.map((f) => (
            <Badge key={f.label}>
              {f.label}: {f.note}
            </Badge>
          ))}
          {config && <Badge>حداکثر {config.max_mb} مگابایت</Badge>}
        </div>
        <input ref={input} type="file" multiple accept={accept} className="hidden" onChange={(e) => (pick(e.target.files), (e.target.value = ''))} />
      </div>

      <div className="space-y-1.5 rounded-xl bg-slate-50 p-3 text-xs dark:bg-slate-800/50">
        <span className="flex items-center gap-1.5 font-medium">
          <Globe className="size-3.5 text-teal-600" /> افزودن صفحه وب (HTML، PDF یا Word از طریق آدرس)
        </span>
        <div className="flex gap-2">
          <input
            dir="ltr"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && addUrl()}
            className={inputClass}
            placeholder="https://example.com/help/refund-policy"
          />
          <Button size="sm" variant="primary" onClick={addUrl} loading={urlSending} disabled={!/^https?:\/\//i.test(url.trim()) || !domains.length}>
            افزودن
          </Button>
        </div>
        <p className="flex items-center gap-1.5 text-slate-500">
          <ShieldCheck className="size-3.5 text-emerald-600" />
          فقط متن قابل‌مشاهده صفحه ایندکس می‌شود؛ متن پنهان و دستورهای مخفی برای هوش مصنوعی حذف و بررسی می‌شوند.
          دامنه: {domains.map((d) => DOMAINS.find((x) => x.key === d)?.label ?? d).join('، ') || '—'}
        </p>
      </div>

      {files.length > 0 && (
        <div className="space-y-3 rounded-xl bg-slate-50 p-3 dark:bg-slate-800/50">
          <ul className="space-y-1 text-xs">
            {files.map((f, i) => (
              <li key={`${f.name}-${i}`} className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate" dir="auto">
                  {f.name}
                </span>
                <span className="text-slate-400">{(f.size / 1024 / 1024).toFixed(1)}MB</span>
                <button type="button" onClick={() => setFiles((cur) => cur.filter((_, j) => j !== i))} className="text-rose-500" aria-label="حذف از فهرست">
                  <XCircle className="size-4" />
                </button>
              </li>
            ))}
          </ul>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-xs">
              <span className="text-slate-500">عنوان (اختیاری{files.length > 1 ? '؛ فقط برای یک فایل' : ''})</span>
              <input dir="auto" value={title} disabled={files.length > 1} onChange={(e) => setTitle(e.target.value)} className={inputClass} placeholder="مثلاً آیین‌نامه مالی ۱۴۰۵" />
            </label>
            <div className="space-y-1 text-xs">
              <span className="text-slate-500">دامنه (agentهایی که سند را می‌بینند)</span>
              <div className="flex flex-wrap gap-1">
                {DOMAINS.map((d) => (
                  <button
                    key={d.key}
                    type="button"
                    onClick={() => setDomains((cur) => (cur.includes(d.key) ? cur.filter((x) => x !== d.key) : [...cur, d.key]))}
                    className={cx(
                      'rounded-full border px-2.5 py-1 transition',
                      domains.includes(d.key)
                        ? 'border-teal-500 bg-teal-50 text-teal-800 dark:bg-teal-950 dark:text-teal-300'
                        : 'border-slate-200 text-slate-500 dark:border-slate-700',
                    )}
                  >
                    {d.label}
                  </button>
                ))}
              </div>
            </div>
          </div>
          <OcrChoice value={ocr} onChange={setOcr} config={config} />
          <div className="flex items-center gap-2">
            <Button variant="primary" size="sm" onClick={upload} loading={sending} disabled={!domains.length}>
              بارگذاری و ایندکس ({files.length})
            </Button>
            {!domains.length && <span className="text-xs text-rose-600">حداقل یک دامنه انتخاب کنید</span>}
          </div>
        </div>
      )}

      {error && (
        <p className="flex items-center gap-2 rounded-lg bg-rose-50 p-2.5 text-xs text-rose-700 dark:bg-rose-950 dark:text-rose-300">
          <AlertTriangle className="size-4 shrink-0" /> {error}
        </p>
      )}

      {jobs.length > 0 && (
        <ul className="space-y-1.5">
          {jobs.slice(0, 8).map((j) => (
            <JobRow key={j.id} job={j} />
          ))}
        </ul>
      )}
    </section>
  )
}

export function OcrChoice({ value, onChange, config }: { value: OcrMode; onChange: (v: OcrMode) => void; config: UploadConfig | null }) {
  const options: { key: OcrMode; label: string; hint: string }[] = [
    { key: 'auto', label: 'خودکار', hint: `فقط برای صفحات اسکن‌شده یا خراب (${config?.ocr_default === 'cloud' ? 'ابری' : 'محلی'})` },
    { key: 'local', label: 'OCR محلی', hint: 'RapidOCR روی همین سرور؛ سند از سازمان خارج نمی‌شود' },
    ...(config?.cloud_allowed ? [{ key: 'cloud' as OcrMode, label: 'OCR ابری', hint: 'دقیق‌تر برای کد و متن لاتین؛ تصویر صفحه به OpenAI ارسال می‌شود' }] : []),
    { key: 'off', label: 'بدون OCR', hint: 'فقط لایه متن PDF' },
  ]
  return (
    <div className="space-y-1.5 text-xs">
      <span className="text-slate-500">OCR (برای PDF اسکن‌شده، PDF خروجی Word با کشیده و تصویر)</span>
      <div className="flex flex-wrap gap-1.5">
        {options.map((o) => (
          <button
            key={o.key}
            type="button"
            title={o.hint}
            onClick={() => onChange(o.key)}
            className={cx(
              'rounded-lg border px-2.5 py-1.5 text-start transition',
              value === o.key ? 'border-teal-500 bg-teal-50 dark:bg-teal-950' : 'border-slate-200 dark:border-slate-700',
            )}
          >
            <span className="block font-medium">{o.label}</span>
            <span className="block text-[10.5px] text-slate-500">{o.hint}</span>
          </button>
        ))}
      </div>
      {value === 'cloud' ? (
        <p className="flex items-center gap-1.5 text-amber-700 dark:text-amber-400">
          <AlertTriangle className="size-3.5" /> تصویر صفحات این سند برای OCR به سرویس ابری OpenAI فرستاده می‌شود.
        </p>
      ) : (
        <p className="flex items-center gap-1.5 text-emerald-700 dark:text-emerald-400">
          <ShieldCheck className="size-3.5" /> OCR روی همین سرور انجام می‌شود و سند از سازمان خارج نمی‌شود.
        </p>
      )}
    </div>
  )
}

function JobRow({ job }: { job: UploadJob }) {
  const s = STATUS[job.status]
  const active = ACTIVE.has(job.status)
  const pct = job.total ? Math.round((job.current / job.total) * 100) : null
  return (
    <li className="rounded-lg border border-slate-200 p-2 text-xs dark:border-slate-800">
      <div className="flex items-center gap-2">
        {active ? (
          <Loader2 className="size-4 shrink-0 animate-spin text-teal-600" />
        ) : job.status === 'done' ? (
          <CheckCircle2 className="size-4 shrink-0 text-emerald-600" />
        ) : (
          <XCircle className="size-4 shrink-0 text-rose-600" />
        )}
        <span className="min-w-0 flex-1 truncate font-medium" dir="auto">
          {job.filename}
        </span>
        <Badge tone={s.tone}>{s.label}</Badge>
      </div>
      <div className="mt-1 flex items-center gap-2 text-slate-500">
        <span className="flex-1" dir="auto">
          {job.error ?? job.message}
        </span>
        {job.result?.extraction && (
          <span className="flex gap-1">
            {Object.entries(job.result.extraction.methods).map(([m, n]) => (
              <Badge key={m} tone={m.includes('ocr') ? 'violet' : 'slate'}>
                {METHOD_LABEL[m] ?? m} ×{n}
              </Badge>
            ))}
          </span>
        )}
      </div>
      {active && pct !== null && (
        <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
          <div className="h-full bg-teal-500 transition-all" style={{ width: `${pct}%` }} />
        </div>
      )}
      <GuardrailNotes job={job} />
    </li>
  )
}

/** Indirect prompt injection found while indexing (quarantined / sanitized chunks, hidden web text). */
function GuardrailNotes({ job }: { job: UploadJob }) {
  const g = job.result?.guardrails
  const web = job.meta?.web
  const quarantined = g?.quarantined?.length ?? 0
  const sanitized = g?.sanitized?.length ?? 0
  const hidden = web?.hidden_injection as string | undefined
  if (!quarantined && !sanitized && !hidden && !job.meta?.source_url) return null
  return (
    <div className="mt-1.5 space-y-1">
      {job.meta?.source_url && (
        <div className="truncate font-mono text-[10.5px] text-slate-400" dir="ltr">
          {job.meta.source_url}
        </div>
      )}
      {(quarantined > 0 || sanitized > 0) && (
        <div className="flex flex-wrap items-center gap-1.5">
          <ShieldAlert className="size-3.5 text-rose-600" />
          {quarantined > 0 && <Badge tone="rose">{quarantined} قطعه قرنطینه شد (ایندکس نشد)</Badge>}
          {sanitized > 0 && <Badge tone="violet">{sanitized} قطعه پاک‌سازی شد</Badge>}
        </div>
      )}
      {g?.quarantined?.slice(0, 3).map((q) => (
        <div key={q.chunk} dir="auto" className="rounded bg-rose-50 p-1.5 text-[11px] text-rose-700 dark:bg-rose-950 dark:text-rose-300">
          {q.preview}…
        </div>
      ))}
      {hidden && (
        <p className="flex items-center gap-1.5 text-amber-700 dark:text-amber-400">
          <AlertTriangle className="size-3.5" /> متن پنهان این صفحه شامل دستور برای هوش مصنوعی بود و حذف شد.
        </p>
      )}
    </div>
  )
}

export const METHOD_LABEL: Record<string, string> = {
  text: 'لایه متن',
  ocr: 'OCR محلی',
  'cloud-ocr': 'OCR ابری',
  empty: 'بدون متن',
  docx: 'Word',
  sheet: 'برگه Excel',
  csv: 'CSV',
  markdown: 'Markdown',
  txt: 'متن',
}
