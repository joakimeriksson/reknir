import { CompanyForm } from '@/types'

export const COMPANY_FORM_LABELS: Record<CompanyForm, string> = {
  [CompanyForm.LIMITED_COMPANY]: 'Aktiebolag',
  [CompanyForm.SOLE_TRADER]: 'Enskild firma',
}

export function companyFormLabel(form?: CompanyForm | null): string {
  return form ? COMPANY_FORM_LABELS[form] : 'Ej vald'
}

/**
 * Guess the company form from the organisation number, only where that is certain
 * (same rule as the backend): an organisationsnummer starting with 5 is an aktiebolag,
 * and a personnummer (third digit 0 or 1) belongs to a sole trader.
 */
export function suggestCompanyForm(orgNumber: string): CompanyForm | null {
  let digits = orgNumber.replace(/\D/g, '')
  if (digits.length === 12) digits = digits.slice(2)
  if (digits.length !== 10) return null
  if (digits[2] === '0' || digits[2] === '1') return CompanyForm.SOLE_TRADER
  if (digits[0] === '5') return CompanyForm.LIMITED_COMPANY
  return null
}
