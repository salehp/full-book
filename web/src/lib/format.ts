// How Full Book writes numbers and dates. One place, so every screen agrees.

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const MONTHS_LONG = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
]
const MINUS = '−'

function group(n: number): string {
  return n.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',')
}

/** US dollars. No cents at $1,000 and above. Below that, cents only when there are some. */
export function money(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return 'not set'
  const sign = value < 0 ? MINUS : ''
  const abs = Math.abs(value)
  if (abs >= 1000) return `${sign}$${group(Math.round(abs))}`
  const cents = Math.round(abs * 100)
  if (cents >= 100000) return `${sign}$1,000`
  const whole = Math.floor(cents / 100)
  if (cents % 100 === 0) return `${sign}$${whole}`
  return `${sign}$${whole}.${String(cents % 100).padStart(2, '0')}`
}

/** Short form for chart axes: $850k, $1.2M. */
export function moneyCompact(value: number): string {
  const sign = value < 0 ? MINUS : ''
  const abs = Math.abs(value)
  if (abs >= 1_000_000) {
    const m = abs / 1_000_000
    return `${sign}$${m >= 10 || Number.isInteger(m) ? Math.round(m) : m.toFixed(1)}M`
  }
  if (abs >= 1000) return `${sign}$${Math.round(abs / 1000)}k`
  return `${sign}$${Math.round(abs)}`
}

interface Parts {
  year: number
  month: number
  day: number
  hours: number
  minutes: number
  seconds: number
  weekday: number
}

// A date with no time ("2027-01-20") is a calendar day. It must not move with
// the reader's time zone, so it is read by hand and never through Date parsing.
function parts(iso: string): Parts | null {
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso)
  if (dateOnly) {
    const [year, month, day] = [Number(dateOnly[1]), Number(dateOnly[2]), Number(dateOnly[3])]
    const weekday = new Date(Date.UTC(year, month - 1, day)).getUTCDay()
    return { year, month, day, hours: 0, minutes: 0, seconds: 0, weekday }
  }
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return {
    year: d.getFullYear(),
    month: d.getMonth() + 1,
    day: d.getDate(),
    hours: d.getHours(),
    minutes: d.getMinutes(),
    seconds: d.getSeconds(),
    weekday: d.getDay(),
  }
}

const two = (n: number) => String(n).padStart(2, '0')

/** "20 Jan 2027" */
export function date(iso: string | null | undefined): string {
  if (!iso) return 'not set'
  const p = parts(iso)
  if (!p) return iso
  return `${p.day} ${MONTHS[p.month - 1]} ${p.year}`
}

const LONG_DATE = new RegExp(`\\b(${MONTHS_LONG.join('|')}) (\\d{1,2}), (\\d{4})\\b`, 'g')

// An amount of $1,000 or more written with cents, such as $315,651.67.
const MONEY_WITH_CENTS = /\$(\d{1,3}(?:,\d{3})+|\d{4,})\.\d{2}(?!\d)/g

/**
 * Text from the backend can carry dates as 2025-06-02 or as June 2, 2025, and
 * amounts with cents. This rewrites each one in the house style, so a rule
 * message reads "2 Jun 2025" and a sentence reads "$315,652", as the amount
 * columns do. Only what is shown changes. The stored text keeps its cents.
 */
export function tidy(text: string): string {
  return text
    .replace(/\b\d{4}-\d{2}-\d{2}\b/g, (iso) => date(iso))
    .replace(LONG_DATE, (_, month: string, day: string, year: string) => `${Number(day)} ${month.slice(0, 3)} ${year}`)
    .replace(MONEY_WITH_CENTS, (amount) => money(Number(amount.slice(1).replace(/,/g, ''))))
}

/** "Tuesday 15 December 2026" */
export function longDate(iso: string): string {
  const p = parts(iso)
  if (!p) return iso
  return `${WEEKDAYS[p.weekday]} ${p.day} ${MONTHS_LONG[p.month - 1]} ${p.year}`
}

/** "02:14:07" in the reader's own time zone. */
export function time(iso: string): string {
  const p = parts(iso)
  if (!p) return iso
  return `${two(p.hours)}:${two(p.minutes)}:${two(p.seconds)}`
}

/** "15 Dec 2026, 02:14" */
export function dateTime(iso: string | null | undefined): string {
  if (!iso) return 'not set'
  const p = parts(iso)
  if (!p) return iso
  return `${p.day} ${MONTHS[p.month - 1]} ${p.year}, ${two(p.hours)}:${two(p.minutes)}`
}

/** 0.71 becomes "71%". */
export function percent(fraction: number, digits = 0): string {
  return `${(fraction * 100).toFixed(digits)}%`
}

/** "420 ms", "1.8 s", "3 min 12 s" */
export function duration(ms: number | null | undefined): string {
  if (ms == null) return ''
  if (ms < 1000) return `${Math.round(ms)} ms`
  const s = ms / 1000
  if (s < 60) return `${s < 10 ? s.toFixed(1) : Math.round(s)} s`
  const whole = Math.round(s)
  const min = Math.floor(whole / 60)
  const rest = whole % 60
  return rest === 0 ? `${min} min` : `${min} min ${rest} s`
}

export function count(n: number): string {
  return group(Math.round(n))
}

/** Model cost. Small numbers keep four decimals so they do not read as zero. */
export function cost(usd: number | null | undefined): string {
  if (usd == null) return ''
  if (usd === 0) return '$0'
  return usd < 1 ? `$${usd.toFixed(4)}` : `$${usd.toFixed(2)}`
}

/** "1 plan", "2 plans" */
export function plural(n: number, one: string, many = `${one}s`): string {
  return `${count(n)} ${n === 1 ? one : many}`
}

/** Whole days from one calendar day to another. */
export function daysBetween(fromIso: string, toIso: string): number {
  const a = parts(fromIso.slice(0, 10))
  const b = parts(toIso.slice(0, 10))
  if (!a || !b) return 0
  const ms = Date.UTC(b.year, b.month - 1, b.day) - Date.UTC(a.year, a.month - 1, a.day)
  return Math.round(ms / 86_400_000)
}
