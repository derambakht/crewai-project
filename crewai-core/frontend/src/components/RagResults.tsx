/**
 * Knowledge-base (RAG) search results and the stages of the pipeline:
 * normalization -> query expansion -> semantic + keyword search -> RRF -> rerank.
 * Used by the knowledge-base page, the trace panel and the chat (sources).
 */
import { BookOpen, ChevronDown, FileText } from 'lucide-react'
import { useState } from 'react'
import type { KnowledgeSearch, RagDiagnostics, RagResult } from '../lib/types'
import { ragCallerLabel } from '../lib/trace'
import { Badge, cx } from './ui'

const STAGE_LABEL: Record<string, string> = {
  expansion_ms: 'گسترش پرسش',
  embedding_ms: 'embedding',
  search_ms: 'جستجو در Qdrant',
  rerank_ms: 'rerank',
  total_ms: 'کل',
}

export const MODE_TITLE: Record<string, string> = {
  hybrid: 'هیبرید (معنایی + کلیدواژه‌ای)',
  semantic: 'معنایی (Semantic Search)',
  keyword: 'کلیدواژه‌ای (BM25)',
}

function score(v: number | null | undefined, digits = 3) {
  return v === null || v === undefined ? '—' : v.toFixed(digits)
}

function ms(v?: number) {
  if (v === undefined) return ''
  return v < 1000 ? `${Math.round(v)}ms` : `${(v / 1000).toFixed(1)}s`
}

function ResultCard({ r, index }: { r: RagResult | KnowledgeSearch['results'][number]; index: number }) {
  const [open, setOpen] = useState(false)
  const full = r as RagResult
  return (
    <li className="rounded-lg border border-slate-200 bg-white p-2.5 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="inline-flex size-5 shrink-0 items-center justify-center rounded-md bg-teal-600 text-[11px] font-bold text-white">
          {index}
        </span>
        <span className="min-w-0 flex-1 truncate text-xs font-semibold" dir="auto" title={r.citation}>
          {r.citation}
        </span>
        {r.rerank_score !== null && r.rerank_score !== undefined && (
          <Badge tone="emerald" className="font-mono">
            rerank {score(r.rerank_score)}
          </Badge>
        )}
        {full.semantic_rank != null && <Badge tone="violet">معنایی #{full.semantic_rank}</Badge>}
        {full.keyword_rank != null && <Badge tone="amber">کلیدواژه #{full.keyword_rank}</Badge>}
        {full.fused_rank != null && <Badge tone="sky">RRF #{full.fused_rank}</Badge>}
      </div>
      <p
        dir="auto"
        className={cx('mt-1.5 text-[12.5px] leading-6 whitespace-pre-wrap text-slate-700 dark:text-slate-300', !open && 'line-clamp-3')}
      >
        {r.text}
      </p>
      {r.text.length > 220 && (
        <button type="button" onClick={() => setOpen((o) => !o)} className="mt-1 text-[11px] text-teal-700 hover:underline dark:text-teal-400">
          {open ? 'کمتر' : 'متن کامل'}
        </button>
      )}
    </li>
  )
}

export function RagResultList({ results, empty }: { results: KnowledgeSearch['results'] | RagResult[]; empty?: string }) {
  if (!results.length)
    return (
      <p className="rounded-lg bg-amber-50 p-2.5 text-xs text-amber-800 dark:bg-amber-950 dark:text-amber-300">
        {empty ?? 'هیچ گزیده‌ای از آستانه rerank عبور نکرد؛ agent باید بگوید پاسخ در اسناد نیست.'}
      </p>
    )
  return (
    <ol className="space-y-2">
      {results.map((r, i) => (
        <ResultCard key={`${r.citation}-${i}`} r={r} index={i + 1} />
      ))}
    </ol>
  )
}

export function RagPipeline({ d }: { d: RagDiagnostics }) {
  return (
    <div className="space-y-3 text-xs">
      {/* 1. normalization */}
      <Stage n={1} title="نرمال‌سازی فارسی">
        <div dir="auto" className="rounded-md bg-slate-50 px-2 py-1.5 font-mono text-[12px] dark:bg-slate-800/60">
          {d.normalized_query}
        </div>
        {d.keyword_terms.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            <span className="text-slate-500">کلیدواژه‌های BM25:</span>
            {d.keyword_terms.map((t) => (
              <Badge key={t} tone="amber" className="font-mono">
                {t}
              </Badge>
            ))}
          </div>
        )}
      </Stage>

      {/* 2. expansion */}
      {(d.expansions.length > 0 || d.expansion_error) && (
        <Stage n={2} title="گسترش پرسش (Semantic Search)">
          {d.expansions.length > 0 ? (
            <ul className="list-inside list-disc space-y-0.5" dir="auto">
              {d.expansions.map((q) => (
                <li key={q}>{q}</li>
              ))}
            </ul>
          ) : (
            <span className="text-rose-600">خطا: {d.expansion_error} (جستجو فقط با پرسش اصلی ادامه یافت)</span>
          )}
        </Stage>
      )}

      {/* 3. search + fusion */}
      <Stage n={3} title="جستجوی معنایی و کلیدواژه‌ای + ادغام RRF">
        <div className="flex flex-wrap gap-1">
          <Badge tone="violet">{d.branches.semantic} شاخه معنایی</Badge>
          <Badge tone="amber">{d.branches.keyword} شاخه کلیدواژه‌ای</Badge>
          <Badge tone="sky">{d.candidates} نامزد</Badge>
          <Badge>{d.backend}</Badge>
          {d.domains?.length ? <Badge>دامنه: {d.domains.join('، ')}</Badge> : null}
        </div>
      </Stage>

      {/* 4. rerank */}
      <Stage n={4} title="Rerank">
        {d.reranker ? (
          <div className="space-y-1">
            <div className="flex flex-wrap gap-1">
              <Badge tone="emerald" className="font-mono">
                {d.reranker}
              </Badge>
              {d.reranked !== undefined && <Badge>{d.reranked} نامزد برتر</Badge>}
              {d.threshold !== undefined && <Badge>آستانه {d.threshold}</Badge>}
            </div>
            {d.rerank_query && (
              <div dir="auto" className="text-slate-500">
                پرسش rerank: {d.rerank_query}
              </div>
            )}
          </div>
        ) : (
          <span className="text-slate-500">{d.rerank_error ? `خطا: ${d.rerank_error} — ترتیب RRF حفظ شد` : 'غیرفعال'}</span>
        )}
      </Stage>

      {d.candidate_list?.length > 0 && <CandidateTable rows={d.candidate_list} />}

      <div className="flex flex-wrap gap-1">
        {Object.entries(d.timings).map(([k, v]) => (
          <Badge key={k} tone={k === 'total_ms' ? 'indigo' : 'slate'}>
            {STAGE_LABEL[k] ?? k}: {ms(v)}
          </Badge>
        ))}
      </div>
    </div>
  )
}

function Stage({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-2">
      <span className="mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full bg-slate-200 text-[10px] font-bold dark:bg-slate-700">
        {n}
      </span>
      <div className="min-w-0 flex-1">
        <div className="mb-1 font-semibold text-slate-600 dark:text-slate-300">{title}</div>
        {children}
      </div>
    </div>
  )
}

function CandidateTable({ rows }: { rows: RagDiagnostics['candidate_list'] }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="rounded-lg border border-slate-200 dark:border-slate-800">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 px-3 py-2 text-start font-semibold text-slate-600 dark:text-slate-300"
      >
        <ChevronDown className={cx('size-4 transition-transform', !open && '-rotate-90 rtl:rotate-90')} />
        رتبه نامزدها در هر مرحله ({rows.length})
      </button>
      {open && (
        <div className="overflow-x-auto border-t border-slate-200 dark:border-slate-800">
          <table className="w-full text-[11.5px]">
            <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/60">
              <tr>
                <th className="px-2 py-1.5 text-start font-medium">بخش سند</th>
                <th className="px-2 py-1.5 font-medium">معنایی</th>
                <th className="px-2 py-1.5 font-medium">کلیدواژه</th>
                <th className="px-2 py-1.5 font-medium">RRF</th>
                <th className="px-2 py-1.5 font-medium">rerank</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr
                  key={c.id}
                  className={cx(
                    'border-t border-slate-100 dark:border-slate-800',
                    c.selected && 'bg-emerald-50/70 dark:bg-emerald-950/40',
                  )}
                >
                  <td className="max-w-[16rem] truncate px-2 py-1" dir="auto" title={`${c.title} › ${c.section}`}>
                    {c.selected && <span className="me-1 text-emerald-600">✓</span>}
                    {c.section || c.title}
                  </td>
                  <td className="px-2 py-1 text-center font-mono">
                    {c.semantic_rank ? `#${c.semantic_rank} (${score(c.semantic_score, 2)})` : '—'}
                  </td>
                  <td className="px-2 py-1 text-center font-mono">{c.keyword_rank ? `#${c.keyword_rank}` : '—'}</td>
                  <td className="px-2 py-1 text-center font-mono">#{c.fused_rank}</td>
                  <td className="px-2 py-1 text-center font-mono">{score(c.rerank_score)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

/** Sources under an assistant answer: the passages its knowledge-base searches returned. */
export function KnowledgeSources({ searches }: { searches: KnowledgeSearch[] }) {
  const [open, setOpen] = useState(false)
  const count = searches.reduce((n, s) => n + s.results.length, 0)
  if (!searches.length) return null
  return (
    <div className="rounded-xl border border-teal-200 bg-teal-50/40 dark:border-teal-900 dark:bg-teal-950/30">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 px-3 py-2 text-start text-xs font-semibold text-teal-800 dark:text-teal-300"
      >
        <BookOpen className="size-4" />
        <span className="flex-1">
          منابع پایگاه دانش: {count} گزیده از {searches.length} جستجو
        </span>
        <ChevronDown className={cx('size-4 transition-transform', !open && '-rotate-90 rtl:rotate-90')} />
      </button>
      {open && (
        <div className="space-y-3 border-t border-teal-200 p-3 dark:border-teal-900">
          {searches.map((s) => (
            <div key={s.id} className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
                <FileText className="size-3.5" />
                <span>{ragCallerLabel(s.caller)}</span>
                <Badge tone="violet">{MODE_TITLE[s.mode] ?? s.mode}</Badge>
                <span dir="auto" className="truncate">
                  «{s.query.slice(0, 90)}»
                </span>
              </div>
              <RagResultList results={s.results} />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
