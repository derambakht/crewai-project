/**
 * Guardrail findings (support_system/guardrails) in the chat and the behind-the-scenes panel.
 *
 * Every finding names the check, its OWASP Top 10 for LLM risk (LLM01...LLM10),
 * where it happened (input, retrieved context, tool data, output, agency...)
 * and what the guardrail did about it (blocked, redacted, sanitized, fixed...).
 */
import { ShieldAlert, ShieldCheck, ShieldX } from 'lucide-react'
import { ACTION_LABEL } from '../lib/trace'
import type { GuardrailFinding, GuardrailReport, GuardrailSeverity } from '../lib/types'
import { Badge, Collapsible, JsonView, type Tone } from './ui'

const STAGE_LABEL: Record<string, string> = {
  api: 'API',
  input: 'ورودی',
  context: 'متن بازیابی‌شده',
  ingest: 'ایندکس پایگاه دانش',
  tool: 'داده ابزار',
  output: 'خروجی',
  agency: 'مجوز ابزار',
  consumption: 'مصرف منابع',
}

const SEVERITY_TONE: Record<GuardrailSeverity, Tone> = {
  info: 'slate',
  low: 'sky',
  medium: 'amber',
  high: 'rose',
  critical: 'rose',
}

const ACTION_TONE: Record<string, Tone> = {
  block: 'rose',
  filter: 'rose',
  redact: 'violet',
  sanitize: 'violet',
  fix: 'indigo',
  annotate: 'amber',
  reask: 'indigo',
  log: 'slate',
  allow: 'emerald',
}

export function FindingRow({ finding }: { finding: GuardrailFinding }) {
  return (
    <li className="space-y-1 rounded-lg border border-slate-200 p-2 text-xs dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-1.5">
        {finding.owasp && (
          <Badge tone="slate" className="font-mono" >
            <span title={finding.owasp_title} dir="ltr">
              {finding.owasp}
            </span>
          </Badge>
        )}
        <span className="font-semibold">{finding.title}</span>
        <Badge tone={ACTION_TONE[finding.action] ?? 'slate'}>{ACTION_LABEL[finding.action] ?? finding.action}</Badge>
        <Badge tone={SEVERITY_TONE[finding.severity]}>{finding.severity}</Badge>
        <span className="text-slate-400">{STAGE_LABEL[finding.stage] ?? finding.stage}</span>
        {typeof finding.score === 'number' && (
          <span className="font-mono text-slate-400" dir="ltr">
            score {finding.score.toFixed(2)}
          </span>
        )}
      </div>
      <div dir="auto" className="text-slate-600 dark:text-slate-300">
        {finding.message}
      </div>
      {finding.details && Object.keys(finding.details).length > 0 && (
        <Collapsible title="جزئیات" className="mt-1">
          <JsonView value={finding.details} maxHeight="max-h-56" />
        </Collapsible>
      )}
      {finding.validator && (
        <div className="font-mono text-[10px] text-slate-400" dir="ltr">
          {finding.validator}
        </div>
      )}
    </li>
  )
}

export function FindingList({ findings }: { findings: GuardrailFinding[] }) {
  return (
    <ul className="space-y-1.5">
      {findings.map((f, i) => (
        <FindingRow key={`${f.check}-${f.ts}-${i}`} finding={f} />
      ))}
    </ul>
  )
}

/** Under an assistant message: what the guardrails did for this answer. */
export function GuardrailSummary({ report }: { report?: GuardrailReport }) {
  if (!report || !report.count) return null
  const visible = report.findings.filter((f) => !(f.check === 'excessive_agency' && f.action === 'allow'))
  if (!visible.length) return null
  const Icon = report.blocked ? ShieldX : report.max_severity === 'high' || report.max_severity === 'critical' ? ShieldAlert : ShieldCheck
  const tone = report.blocked ? 'text-rose-600 dark:text-rose-400' : 'text-indigo-600 dark:text-indigo-400'
  return (
    <Collapsible
      className="mt-2"
      title={
        <span className="flex items-center gap-1.5">
          <Icon className={`size-4 ${tone}`} />
          گاردریل‌ها: {report.blocked ? 'درخواست مسدود شد' : `${visible.length} مورد بررسی و رسیدگی شد`}
        </span>
      }
      right={
        report.budget ? (
          <span className="font-mono text-[10px] font-normal text-slate-400" dir="ltr">
            {report.budget.llm_calls} LLM · {report.budget.tool_calls} tools · {report.budget.tokens || report.budget.estimated_tokens} tok
          </span>
        ) : undefined
      }
    >
      <FindingList findings={visible} />
    </Collapsible>
  )
}

/** Details of a guardrail_check step in the timeline. */
export function GuardrailStepDetails({ data }: { data: Record<string, any> }) {
  const findings: GuardrailFinding[] = data.findings ?? []
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <Badge tone="slate">{STAGE_LABEL[data.stage] ?? data.stage}</Badge>
        <Badge tone={ACTION_TONE[data.action] ?? 'slate'}>{ACTION_LABEL[data.action] ?? data.action}</Badge>
        {typeof data.duration_ms === 'number' && (
          <span className="font-mono text-slate-400" dir="ltr">
            {data.duration_ms.toFixed(1)} ms
          </span>
        )}
      </div>
      {findings.length > 0 ? <FindingList findings={findings} /> : <div className="text-xs text-emerald-600">بدون مورد مشکوک</div>}
      {data.details && Object.keys(data.details).length > 0 && (
        <Collapsible title="جزئیات بررسی">
          <JsonView value={data.details} />
        </Collapsible>
      )}
    </div>
  )
}
