const wholeKronor = new Intl.NumberFormat('sv-SE', { maximumFractionDigits: 0, minimumFractionDigits: 0 })
const withOre = new Intl.NumberFormat('sv-SE', { maximumFractionDigits: 2, minimumFractionDigits: 2 })

/** 18158 -> "18 158" */
export function formatAmount(value: number | null | undefined): string {
  // `|| 0` turns -0 into 0, so a zero is never shown as "−0"
  return wholeKronor.format(Math.round(value ?? 0) || 0)
}

/** 18158 -> "18 158 kr" */
export function formatKr(value: number | null | undefined): string {
  return `${formatAmount(value)} kr`
}

/** 18158.5 -> "18 158,50" */
export function formatAmountOre(value: number | null | undefined): string {
  return withOre.format(value || 0)
}

/** Parse what a Swedish user types: "18 158,50", "18158.5", "18 158 kr". Null if it is not a number. */
export function parseAmount(text: string): number | null {
  const cleaned = text.replace(/\s|kr/gi, '').replace('\u2212', '-').replace(',', '.')
  if (cleaned === '' || !/^-?\d+(\.\d+)?$/.test(cleaned)) return null
  return Number(cleaned)
}

/** "2025-12-31" -> "31 dec 2025" */
export function formatDateLong(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(`${iso}T00:00:00`)
  return d.toLocaleDateString('sv-SE', { day: 'numeric', month: 'short', year: 'numeric' }).replace('.', '')
}
