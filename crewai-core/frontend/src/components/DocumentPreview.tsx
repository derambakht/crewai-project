/**
 * What was extracted from a document, page by page: method (text layer / OCR),
 * Persian text-health score, OCR confidence and warnings - so a person can check
 * a scanned or Word-exported document before trusting the answers built on it.
 */
import { AlertTriangle, FileSearch } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { DocumentPreview as Preview, OcrMode, RagDocument, UploadConfig } from '../lib/types'
import { METHOD_LABEL, OcrChoice } from './UploadPanel'
import { Badge, Button, cx, Modal, Spinner } from './ui'

function scoreTone(score: number | null) {
  if (score === null) return 'slate' as const
  return score >= 0.8 ? ('emerald' as const) : score >= 0.45 ? ('amber' as const) : ('rose' as const)
}

export function DocumentPreviewModal({
  doc,
  config,
  onClose,
  onReprocess,
}: {
  doc: RagDocument | null
  config: UploadConfig | null
  onClose: () => void
  onReprocess: (docId: string, ocr?: OcrMode) => Promise<void>
}) {
  const [preview, setPreview] = useState<Preview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [page, setPage] = useState(0)
  const [ocr, setOcr] = useState<OcrMode>('auto')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    setPreview(null)
    setError(null)
    setPage(0)
    if (!doc) return
    setOcr(doc.ocr ?? 'auto')
    api
      .documentPreview(doc.doc_id)
      .then(setPreview)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
  }, [doc])

  const pages = preview?.report?.pages ?? []
  const current = pages[page]

  return (
    <Modal
      open={!!doc}
      onClose={onClose}
      wide
      title={
        <span className="flex items-center gap-2">
          <FileSearch className="size-4 text-teal-600" /> متن استخراج‌شده: <span dir="auto">{doc?.title}</span>
        </span>
      }
    >
      {error && <p className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700 dark:bg-rose-950 dark:text-rose-300">{error}</p>}
      {!preview && !error && (
        <p className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> در حال خواندن… (اگر استخراج قبلاً ذخیره نشده باشد ممکن است OCR اجرا شود)
        </p>
      )}
      {preview && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-1.5 text-xs">
            <Badge>{preview.report?.kind}</Badge>
            {preview.summary &&
              Object.entries(preview.summary.methods).map(([m, n]) => (
                <Badge key={m} tone={m.includes('ocr') ? 'violet' : m === 'empty' ? 'rose' : 'slate'}>
                  {METHOD_LABEL[m] ?? m} ×{n}
                </Badge>
              ))}
            {preview.summary?.score != null && <Badge tone={scoreTone(preview.summary.score)}>سلامت متن: {preview.summary.score}</Badge>}
            {preview.report?.ocr_engine && <Badge tone="violet">{preview.report.ocr_engine}</Badge>}
            <Badge>{preview.sections.length} بخش</Badge>
          </div>
          {preview.report?.warnings.map((w) => (
            <p key={w} className="flex items-center gap-1.5 text-xs text-amber-700 dark:text-amber-400">
              <AlertTriangle className="size-3.5" /> {w}
            </p>
          ))}

          {pages.length > 1 && (
            <div className="flex flex-wrap gap-1">
              {pages.map((p, i) => (
                <button
                  key={p.page}
                  type="button"
                  onClick={() => setPage(i)}
                  title={`${METHOD_LABEL[p.method] ?? p.method}${p.score !== null ? ` · ${p.score}` : ''}`}
                  className={cx(
                    'rounded-md border px-2 py-0.5 text-xs transition',
                    i === page ? 'border-teal-500 bg-teal-50 dark:bg-teal-950' : 'border-slate-200 dark:border-slate-700',
                    p.method.includes('ocr') && 'font-bold text-violet-700 dark:text-violet-300',
                    p.method === 'empty' && 'text-rose-600',
                  )}
                >
                  {p.label || p.page}
                </button>
              ))}
            </div>
          )}

          {current && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <span className="font-semibold">{current.label}</span>
                <Badge tone={current.method.includes('ocr') ? 'violet' : current.method === 'empty' ? 'rose' : 'slate'}>
                  {METHOD_LABEL[current.method] ?? current.method}
                </Badge>
                {current.score !== null && <Badge tone={scoreTone(current.score)}>سلامت متن فارسی: {current.score}</Badge>}
                {current.confidence !== null && <Badge tone="violet">اطمینان OCR: {current.confidence}</Badge>}
                <Badge>{current.chars} نویسه</Badge>
              </div>
              {current.warnings.map((w) => (
                <p key={w} className="flex items-center gap-1.5 text-xs text-amber-700 dark:text-amber-400">
                  <AlertTriangle className="size-3.5 shrink-0" /> {w}
                </p>
              ))}
              <pre
                dir="rtl"
                className="max-h-[45vh] overflow-auto rounded-lg bg-slate-50 p-3 font-sans text-[13px] leading-7 whitespace-pre-wrap dark:bg-slate-800/60"
              >
                {current.text || '— متنی استخراج نشد —'}
              </pre>
            </div>
          )}

          {doc?.uploaded && (
            <div className="space-y-2 border-t border-slate-200 pt-3 dark:border-slate-800">
              <OcrChoice value={ocr} onChange={setOcr} config={config} />
              <Button
                size="sm"
                loading={busy}
                onClick={async () => {
                  setBusy(true)
                  try {
                    await onReprocess(doc.doc_id, ocr)
                    onClose()
                  } finally {
                    setBusy(false)
                  }
                }}
              >
                استخراج و ایندکس دوباره با این تنظیم
              </Button>
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}
