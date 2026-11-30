/**
 * Friendly views for data returned by MCP tools (HR system, finance system...).
 *
 *   DataView     picks the right view for any JSON value
 *   DataGrid     list of records: search, sort, paging, expandable rows
 *   DetailsView  one record: header card + labelled fields, nested lists as grids
 *
 * Field names are translated with FIELD_LABELS, enum values (status, leave type,
 * installment status...) become coloured badges, ISO dates are shown in the
 * Persian calendar and amounts get thousand separators.
 */
import { ArrowDown, ArrowUp, ChevronDown, ChevronLeft, ChevronRight, Search, X } from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import { Badge, cx, JsonView, type Tone } from './ui'

type Row = Record<string, unknown>

// ------------------------------------------------------------------ vocabulary
const FIELD_LABELS: Record<string, string> = {
  // common
  id: 'شناسه',
  name: 'نام',
  title: 'عنوان',
  description: 'توضیحات',
  status: 'وضعیت',
  created_at: 'تاریخ ثبت',
  updated_at: 'آخرین تغییر',
  // HR system
  full_name: 'نام و نام خانوادگی',
  employee_code: 'کد پرسنلی',
  first_name: 'نام',
  last_name: 'نام خانوادگی',
  email: 'ایمیل',
  phone: 'تلفن',
  position: 'سمت',
  hire_date: 'تاریخ استخدام',
  salary: 'حقوق',
  department: 'دپارتمان',
  department_id: 'شناسه دپارتمان',
  employee: 'کارمند',
  employee_id: 'شناسه کارمند',
  employee_count: 'تعداد کارمندان',
  employees: 'کارمندان',
  average_salary: 'میانگین حقوق',
  total_employees: 'کل کارمندان',
  by_status: 'به تفکیک وضعیت',
  by_department: 'به تفکیک دپارتمان',
  leave_type: 'نوع مرخصی',
  start_date: 'از تاریخ',
  end_date: 'تا تاریخ',
  days: 'تعداد روز',
  reason: 'دلیل',
  leaves: 'مرخصی‌ها',
  pending_leaves: 'مرخصی‌های در انتظار',
  pending_leave_requests: 'درخواست‌های مرخصی در انتظار',
  total_monthly_payroll: 'مجموع حقوق ماهانه',
  count: 'تعداد',
  active: 'فعال',
  on_leave: 'در مرخصی',
  terminated: 'پایان همکاری',
  pending: 'در انتظار بررسی',
  approved: 'تأییدشده',
  rejected: 'ردشده',
  // finance system
  studentId: 'شناسه دانشجو',
  fullName: 'نام دانشجو',
  nationalCode: 'کد ملی',
  mobile: 'موبایل',
  totalAmount: 'کل مبلغ',
  totalPaid: 'پرداخت‌شده',
  totalRemaining: 'مانده',
  overdueAmount: 'مبلغ معوق',
  overdueInstallmentsCount: 'تعداد اقساط معوق',
  nextInstallment: 'قسط بعدی',
  courses: 'دوره‌ها',
  courseTitle: 'دوره',
  courseName: 'دوره',
  amount: 'مبلغ',
  paidAmount: 'پرداختی',
  remainingAmount: 'مانده',
  dueDate: 'سررسید',
  dueDatePersian: 'سررسید',
  paymentDate: 'تاریخ پرداخت',
  paymentDatePersian: 'تاریخ پرداخت',
  paidAtPersian: 'تاریخ پرداخت',
  statusTitle: 'وضعیت',
  method: 'روش پرداخت',
  methodTitle: 'روش پرداخت',
  referenceNumber: 'شماره پیگیری',
  trackingCode: 'شماره پیگیری',
  delayDays: 'روز تأخیر',
  daysOverdue: 'روز تأخیر',
  installmentNumber: 'شماره قسط',
  installmentId: 'شناسه قسط',
  installmentsCount: 'تعداد اقساط',
  paidInstallmentsCount: 'اقساط پرداخت‌شده',
  enrollmentId: 'شناسه ثبت‌نام',
  paidAt: 'تاریخ پرداخت',
  number: 'شماره',
  installments: 'اقساط',
  payments: 'پرداخت‌ها',
}

const ENUMS: Record<string, { label: string; tone: Tone }> = {
  active: { label: 'فعال', tone: 'emerald' },
  on_leave: { label: 'در مرخصی', tone: 'amber' },
  terminated: { label: 'پایان همکاری', tone: 'rose' },
  pending: { label: 'در انتظار بررسی', tone: 'amber' },
  approved: { label: 'تأییدشده', tone: 'emerald' },
  rejected: { label: 'ردشده', tone: 'rose' },
  annual: { label: 'استحقاقی', tone: 'sky' },
  sick: { label: 'استعلاجی', tone: 'violet' },
  unpaid: { label: 'بدون حقوق', tone: 'slate' },
  Paid: { label: 'پرداخت شده', tone: 'emerald' },
  PartiallyPaid: { label: 'پرداخت ناقص', tone: 'amber' },
  Pending: { label: 'در انتظار پرداخت', tone: 'sky' },
  Overdue: { label: 'معوق', tone: 'rose' },
}

const ENUM_KEYS = /^(status|leave_type|type|state)$/i
const MONEY_KEYS = /(salary|payroll|amount|paid|remaining|price|balance|debt|fee)/i
const LTR_KEYS = /(email|phone|mobile|code|number|url)$/i

function humanize(key: string) {
  return key
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/_/g, ' ')
    .replace(/^\w/, (c) => c.toUpperCase())
}

export const fieldLabel = (key: string) => FIELD_LABELS[key] ?? humanize(key)

const ISO_DATE = /^\d{4}-\d{2}-\d{2}(T[\d:.]+(Z|[+-]\d{2}:?\d{2})?)?$/
const faDate = new Intl.DateTimeFormat('fa-IR-u-ca-persian', { year: 'numeric', month: 'long', day: 'numeric' })
const faDateTime = new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
  year: 'numeric',
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
})

const isRecord = (v: unknown): v is Row => !!v && typeof v === 'object' && !Array.isArray(v)
const isRecordList = (v: unknown): v is Row[] => Array.isArray(v) && v.length > 0 && v.every(isRecord)

/** A short text for a nested record inside a grid cell (e.g. an employee or department). */
function recordLabel(r: Row): string {
  if (r.first_name || r.last_name) return [r.first_name, r.last_name].filter(Boolean).join(' ')
  for (const k of ['full_name', 'fullName', 'name', 'title', 'courseTitle']) if (r[k]) return String(r[k])
  return Object.entries(r)
    .filter(([, v]) => v !== null && typeof v !== 'object')
    .slice(0, 3)
    .map(([k, v]) => `${fieldLabel(k)}: ${v}`)
    .join(' · ')
}

/** The value as plain text (for search and sort). */
function plain(v: unknown): string {
  if (v === null || v === undefined) return ''
  if (isRecord(v)) return recordLabel(v)
  if (Array.isArray(v)) return v.map(plain).join(', ')
  if (typeof v === 'string' && ENUMS[v]) return `${ENUMS[v].label} ${v}`
  return String(v)
}

/** One value, nicely formatted. `row` lets "statusTitle" borrow the colour of "status". */
export function Value({ k, v, row, wrap }: { k: string; v: unknown; row?: Row; wrap?: boolean }) {
  if (v === null || v === undefined || v === '') return <span className="text-slate-300 dark:text-slate-600">—</span>
  if (typeof v === 'boolean') return <span className={v ? 'text-emerald-600' : 'text-rose-500'}>{v ? '✓ بله' : '✗ خیر'}</span>
  if (typeof v === 'string' && ENUMS[v] && (ENUM_KEYS.test(k) || k.endsWith('Status') || k.endsWith('_status'))) {
    return <Badge tone={ENUMS[v].tone}>{ENUMS[v].label}</Badge>
  }
  if (k === 'statusTitle' && row && typeof row.status === 'string' && ENUMS[row.status]) {
    return <Badge tone={ENUMS[row.status].tone}>{String(v)}</Badge>
  }
  if (typeof v === 'number') {
    const money = MONEY_KEYS.test(k) && !/count|days|number|id$/i.test(k)
    return (
      <span className="tabular-nums" title={String(v)}>
        {v.toLocaleString('fa-IR')}
        {money && Math.abs(v) >= 1000 && <span className="ms-1 text-[10px] text-slate-400">تومان</span>}
      </span>
    )
  }
  if (typeof v === 'string' && ISO_DATE.test(v)) {
    const d = new Date(v.length === 10 ? `${v}T00:00:00` : v)
    if (!Number.isNaN(d.getTime())) {
      return (
        <span title={v} className="whitespace-nowrap">
          {(v.length === 10 ? faDate : faDateTime).format(d)}
        </span>
      )
    }
  }
  if (isRecord(v)) return <span dir="auto">{recordLabel(v)}</span>
  if (Array.isArray(v)) {
    if (!v.length) return <span className="text-slate-300">—</span>
    if (v.every((x) => x === null || typeof x !== 'object'))
      return (
        <span className="flex flex-wrap gap-1">
          {v.map((x, i) => (
            <Badge key={i}>{String(x)}</Badge>
          ))}
        </span>
      )
    return <span className="text-slate-500">{v.length.toLocaleString('fa-IR')} مورد</span>
  }
  const text = String(v)
  if (LTR_KEYS.test(k) || /^[\w.+-]+@[\w-]+\.[\w.]+$/.test(text))
    return (
      <span dir="ltr" className="font-mono text-[11.5px]">
        {text}
      </span>
    )
  if (text.length > 48 && !wrap)
    return (
      <span dir="auto" title={text} className="block max-w-72 truncate">
        {text}
      </span>
    )
  return <span dir="auto">{text}</span>
}

// ------------------------------------------------------------------ columns
interface Column {
  key: string
  label: string
  get: (r: Row) => unknown
  render: (r: Row) => ReactNode
  numeric: boolean
}

const MAX_COLUMNS = 7
// Shown in the expandable row details instead of the grid when a record is wide.
const SECONDARY_KEYS = ['email', 'phone', 'mobile', 'nationalCode', 'created_at', 'updated_at', 'description']

function buildColumns(rows: Row[]): Column[] {
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))]
  const has = (k: string) => keys.includes(k)
  const allEmpty = (k: string) => rows.every((r) => r[k] === null || r[k] === undefined || r[k] === '')
  const hidden = new Set<string>()
  for (const k of keys) {
    if (allEmpty(k)) hidden.add(k)
    // department_id next to a department object, dueDate next to dueDatePersian, status next to statusTitle
    if (k.endsWith('_id') && rows.some((r) => isRecord(r[k.slice(0, -3)]))) hidden.add(k)
    if (has(`${k}Persian`) || has(`${k}Title`)) hidden.add(k)
    // long nested lists are opened from the row details
    if (rows.some((r) => isRecordList(r[k]))) hidden.add(k)
  }
  // Wide records: keep the grid readable, the rest is in the row details.
  const visibleCount = keys.filter((k) => !hidden.has(k)).length
  if (visibleCount > MAX_COLUMNS) {
    for (const k of SECONDARY_KEYS) if (keys.includes(k)) hidden.add(k)
    // technical ids (id, enrollmentId, installmentId...) are in the row details
    for (const k of keys) if (k === 'id' || /[a-z]Id$/.test(k)) hidden.add(k)
  }
  const cols: Column[] = []
  const mergeName = has('first_name') && has('last_name')
  for (const k of keys) {
    if (hidden.has(k)) continue
    if (mergeName && k === 'last_name') continue
    if (mergeName && k === 'first_name') {
      cols.push({
        key: 'full_name',
        label: FIELD_LABELS.full_name,
        get: (r) => `${r.first_name ?? ''} ${r.last_name ?? ''}`.trim(),
        render: (r) => <span className="font-semibold">{`${r.first_name ?? ''} ${r.last_name ?? ''}`.trim()}</span>,
        numeric: false,
      })
      continue
    }
    const numeric = rows.every((r) => r[k] === null || r[k] === undefined || typeof r[k] === 'number')
    cols.push({
      key: k,
      label: fieldLabel(k),
      get: (r) => r[k],
      render: (r) => <Value k={k} v={r[k]} row={r} />,
      numeric,
    })
  }
  return cols
}

// ------------------------------------------------------------------ grid
const PAGE = 8

export function DataGrid({ rows, title }: { rows: Row[]; title?: ReactNode }) {
  const columns = useMemo(() => buildColumns(rows), [rows])
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null)
  const [page, setPage] = useState(0)
  const [open, setOpen] = useState<number | null>(null)

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    let list = rows.map((r, i) => ({ r, i }))
    if (q) list = list.filter(({ r }) => Object.values(r).some((v) => plain(v).toLowerCase().includes(q)))
    if (sort) {
      const col = columns.find((c) => c.key === sort.key)
      if (col)
        list = [...list].sort((a, b) => {
          const x = col.get(a.r)
          const y = col.get(b.r)
          if (typeof x === 'number' && typeof y === 'number') return (x - y) * sort.dir
          return plain(x).localeCompare(plain(y), 'fa') * sort.dir
        })
    }
    return list
  }, [rows, query, sort, columns])

  const pages = Math.max(1, Math.ceil(shown.length / PAGE))
  const current = Math.min(page, pages - 1)
  const visible = shown.slice(current * PAGE, current * PAGE + PAGE)

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-3 py-2 dark:border-slate-800">
        {title && <div className="text-[12.5px] font-bold">{title}</div>}
        <Badge>{rows.length.toLocaleString('fa-IR')} ردیف</Badge>
        <div className="flex-1" />
        {rows.length > 4 && (
          <label className="flex items-center gap-1.5 rounded-lg bg-slate-100 px-2 py-1 dark:bg-slate-800">
            <Search className="size-3.5 text-slate-400" />
            <input
              value={query}
              onChange={(e) => {
                setQuery(e.target.value)
                setPage(0)
              }}
              placeholder="جستجو…"
              className="w-32 bg-transparent text-xs outline-none placeholder:text-slate-400"
            />
          </label>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-[12px]">
          <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/70">
            <tr>
              <th className="w-6" />
              {columns.map((c) => (
                <th
                  key={c.key}
                  title={c.key}
                  onClick={() => setSort((s) => (s?.key === c.key ? (s.dir === 1 ? { key: c.key, dir: -1 } : null) : { key: c.key, dir: 1 }))}
                  className="cursor-pointer px-2.5 py-2 text-start font-semibold whitespace-nowrap select-none hover:text-slate-800 dark:hover:text-slate-200"
                >
                  <span className="inline-flex items-center gap-1">
                    {c.label}
                    {sort?.key === c.key &&
                      (sort.dir === 1 ? <ArrowUp className="size-3" /> : <ArrowDown className="size-3" />)}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map(({ r, i }) => (
              <RowView key={i} row={r} columns={columns} open={open === i} onToggle={() => setOpen(open === i ? null : i)} />
            ))}
            {!visible.length && (
              <tr>
                <td colSpan={columns.length + 1} className="px-3 py-6 text-center text-xs text-slate-400">
                  موردی پیدا نشد.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {open !== null && rows[open] && (
        <div className="animate-fade-in border-t border-indigo-100 bg-indigo-50/30 p-3 dark:border-indigo-900 dark:bg-indigo-950/20">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-[11px] font-bold text-indigo-600 dark:text-indigo-300">جزئیات ردیف انتخاب‌شده</span>
            <button
              onClick={() => setOpen(null)}
              className="rounded p-1 text-slate-400 hover:bg-white hover:text-slate-600 dark:hover:bg-slate-800"
              title="بستن"
            >
              <X className="size-3.5" />
            </button>
          </div>
          <DetailsView value={rows[open]} compact />
        </div>
      )}
      <div className="flex items-center justify-between gap-2 border-t border-slate-100 px-3 py-1.5 text-[11px] text-slate-500 dark:border-slate-800">
        <span className="text-slate-400">برای دیدن همه جزئیات، روی هر ردیف کلیک کنید.</span>
        {pages > 1 && (
          <span className="flex items-center gap-1">
            <span className="me-1">
              {(current * PAGE + 1).toLocaleString('fa-IR')}–{Math.min(shown.length, (current + 1) * PAGE).toLocaleString('fa-IR')} از{' '}
              {shown.length.toLocaleString('fa-IR')}
            </span>
            <button
              disabled={current === 0}
              onClick={() => setPage(current - 1)}
              className="rounded p-1 hover:bg-slate-100 disabled:opacity-30 dark:hover:bg-slate-800"
              title="قبلی"
            >
              <ChevronRight className="size-4" />
            </button>
            <span className="tabular-nums">
              {(current + 1).toLocaleString('fa-IR')} / {pages.toLocaleString('fa-IR')}
            </span>
            <button
              disabled={current >= pages - 1}
              onClick={() => setPage(current + 1)}
              className="rounded p-1 hover:bg-slate-100 disabled:opacity-30 dark:hover:bg-slate-800"
              title="بعدی"
            >
              <ChevronLeft className="size-4" />
            </button>
          </span>
        )}
      </div>
    </div>
  )
}

function RowView({ row, columns, open, onToggle }: { row: Row; columns: Column[]; open: boolean; onToggle: () => void }) {
  return (
    <>
      <tr
        onClick={onToggle}
        className={cx(
          'cursor-pointer border-t border-slate-100 transition-colors dark:border-slate-800',
          open ? 'bg-indigo-50/60 dark:bg-indigo-950/40' : 'hover:bg-slate-50 dark:hover:bg-slate-800/50',
        )}
      >
        <td className="ps-2 text-slate-400">
          <ChevronDown className={cx('size-3.5 transition-transform', !open && 'rotate-90')} />
        </td>
        {columns.map((c) => (
          <td key={c.key} className="px-2.5 py-2 align-middle whitespace-nowrap">
            {c.render(row)}
          </td>
        ))}
      </tr>
    </>
  )
}

// ------------------------------------------------------------------ details
function initials(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0])
    .join('‌')
}

/** Header of a person-like record: avatar, name, position/code and status. */
function RecordHeader({ r }: { r: Row }) {
  const name = (r.first_name || r.last_name ? `${r.first_name ?? ''} ${r.last_name ?? ''}` : (r.full_name ?? r.fullName ?? r.name)) as
    | string
    | undefined
  if (!name || typeof name !== 'string') return null
  const sub = [r.position, isRecord(r.department) ? recordLabel(r.department) : r.department, r.employee_code ?? r.nationalCode]
    .filter((x) => x !== null && x !== undefined && x !== '')
    .map(String)
  return (
    <div className="flex items-center gap-3 rounded-xl bg-linear-to-l from-indigo-50 to-violet-50 p-3 dark:from-indigo-950/40 dark:to-violet-950/40">
      <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-linear-to-br from-indigo-500 to-violet-600 text-sm font-bold text-white">
        {initials(name.trim())}
      </span>
      <div className="min-w-0 flex-1">
        <div className="truncate font-bold">{name.trim()}</div>
        {sub.length > 0 && <div className="truncate text-xs text-slate-500">{sub.join(' · ')}</div>}
      </div>
      {typeof r.status === 'string' && <Value k="status" v={r.status} row={r} />}
    </div>
  )
}

const HEADER_KEYS = new Set(['first_name', 'last_name', 'full_name', 'fullName', 'name', 'position', 'status'])

export function DetailsView({ value, compact }: { value: Row; compact?: boolean }) {
  const header = !compact || value.first_name || value.full_name || value.fullName ? <RecordHeader r={value} /> : null
  const keys = Object.keys(value)
  const named = !!(value.name || value.title || value.first_name || value.full_name || value.fullName)
  const skip = (k: string) =>
    (header && HEADER_KEYS.has(k)) ||
    (compact && named && k === 'id' && !header) ||
    keys.includes(`${k}Persian`) ||
    keys.includes(`${k}Title`) ||
    (k.endsWith('_id') && isRecord(value[k.slice(0, -3)]))
  const entries = Object.entries(value).filter(([k]) => !skip(k))
  const scalars = entries.filter(([, v]) => !isRecord(v) && !isRecordList(v))
  const records = entries.filter(([, v]) => isRecord(v))
  const lists = entries.filter(([, v]) => isRecordList(v))

  return (
    <div className="space-y-3">
      {header}
      {scalars.length > 0 && (
        <dl className={cx('grid gap-2', compact ? 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-4' : 'grid-cols-2 sm:grid-cols-3')}>
          {scalars.map(([k, v]) => (
            <div
              key={k}
              className="min-w-0 rounded-lg border border-slate-100 bg-white px-2.5 py-2 dark:border-slate-800 dark:bg-slate-900"
            >
              <dt className="truncate text-[10.5px] text-slate-400" title={k}>
                {fieldLabel(k)}
              </dt>
              <dd className="mt-0.5 text-[12.5px] font-semibold wrap-break-word">
                <Value k={k} v={v} row={value} wrap />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {records.map(([k, v]) => (
        <section key={k} className="space-y-1.5">
          <h4 className="text-[11.5px] font-bold text-slate-500">{fieldLabel(k)}</h4>
          <DetailsView value={v as Row} compact />
        </section>
      ))}
      {lists.map(([k, v]) => (
        <DataGrid key={k} rows={v as Row[]} title={fieldLabel(k)} />
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ entry point
function parse(value: unknown): unknown {
  if (typeof value !== 'string') return value
  const t = value.trim()
  if (!/^[[{]/.test(t)) return value
  try {
    return JSON.parse(t)
  } catch {
    return value
  }
}

/** Any tool result: list → grid, record → details, anything else → text/JSON. */
export function DataView({ value }: { value: unknown }) {
  const data = parse(value)
  if (isRecordList(data)) return <DataGrid rows={data} />
  if (isRecord(data)) return <DetailsView value={data} />
  if (Array.isArray(data) && data.length === 0)
    return <div className="rounded-lg bg-slate-50 p-3 text-center text-xs text-slate-400 dark:bg-slate-800/60">نتیجه‌ای برنگشت.</div>
  if (typeof data === 'string')
    return (
      <div dir="auto" className="rounded-lg bg-slate-50 p-3 text-[12.5px] leading-6 whitespace-pre-wrap dark:bg-slate-800/60">
        {data}
      </div>
    )
  return <JsonView value={data} />
}

/** True when the value is worth a grid/details view (not an error string). */
export function isStructured(value: unknown) {
  const data = parse(value)
  return isRecordList(data) || isRecord(data)
}
