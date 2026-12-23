import type { ClosingOverview } from '@/types'

const MONTHS = ['januari', 'februari', 'mars', 'april', 'maj', 'juni', 'juli', 'augusti', 'september', 'oktober', 'november', 'december']

/** "2025-12-31" -> "31 december 2025" */
export function longDate(iso: string | null | undefined): string {
  if (!iso) return ''
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  return `${d} ${MONTHS[m - 1]} ${y}`
}

/** "1 januari – 31 december 2025" */
export function periodText(start: string, end: string): string {
  const [ys, ms, ds] = start.split('-').map(Number)
  const [ye, me, de] = end.split('-').map(Number)
  if (ys === ye) return `${ds} ${MONTHS[ms - 1]} – ${de} ${MONTHS[me - 1]} ${ye}`
  return `${longDate(start)} – ${longDate(end)}`
}

export function basisLabel(overview: ClosingOverview): string {
  return overview.company.accounting_basis === 'cash' ? 'Kontantmetoden' : 'Faktureringsmetoden'
}

export function vatLabel(overview: ClosingOverview): string {
  if (!overview.company.is_vat_registered) return 'Ej momsregistrerat'
  const period = { monthly: 'månadsvis', quarterly: 'kvartalsvis', yearly: 'årsvis' }[overview.company.vat_reporting_period]
  return `Momsregistrerat, ${period}`
}

export function isSoleTrader(overview: ClosingOverview): boolean {
  return overview.profile?.form === 'sole_trader'
}

/** The day after an ISO date, computed in UTC so the time zone cannot shift it. */
export function nextDay(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d + 1)).toISOString().slice(0, 10)
}
