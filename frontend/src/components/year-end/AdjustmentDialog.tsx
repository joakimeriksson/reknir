import { useState } from 'react'
import SimpleDialog from '@/components/SimpleDialog'
import type { Account, AdjustmentInput, AdjustmentKind, ClosingAdjustment } from '@/types'
import { formatAmount, parseAmount } from '@/utils/format'

interface Props {
  kind: AdjustmentKind
  initial: ClosingAdjustment | null
  accounts: Account[]
  fiscalYearEnd: string
  nextYearStart: string
  socialFeeRate: number
  currentBalances: Record<string, number>
  saving: boolean
  onSubmit: (data: AdjustmentInput) => void
  onClose: () => void
}

// Which side the user picks, and suggestions for the balance account
const LAYOUT: Record<string, { pick: 'debit' | 'credit' | 'both' | 'none'; pickLabel?: string; balanceOptions?: [number, string][] }> = {
  prepaid_expense: {
    pick: 'credit',
    pickLabel: 'Kostnadskonto (det som betalats i förväg)',
    balanceOptions: [
      [1710, '1710 Förutbetalda hyreskostnader'],
      [1730, '1730 Förutbetalda försäkringspremier'],
      [1790, '1790 Övriga förutbetalda kostnader'],
    ],
  },
  accrued_expense: {
    pick: 'debit',
    pickLabel: 'Kostnadskonto',
    balanceOptions: [
      [2990, '2990 Övriga upplupna kostnader'],
      [2960, '2960 Upplupna räntekostnader'],
    ],
  },
  prepaid_income: { pick: 'debit', pickLabel: 'Intäktskonto', balanceOptions: [[2970, '2970 Förutbetalda intäkter']] },
  accrued_income: { pick: 'credit', pickLabel: 'Intäktskonto', balanceOptions: [[1790, '1790 Upplupna intäkter']] },
  vacation_pay: { pick: 'none' },
  inventory: { pick: 'none' },
  other: { pick: 'both' },
}

export default function AdjustmentDialog({
  kind,
  initial,
  accounts,
  fiscalYearEnd,
  nextYearStart,
  socialFeeRate,
  currentBalances,
  saving,
  onSubmit,
  onClose,
}: Props) {
  const layout = LAYOUT[kind.key] ?? LAYOUT.other
  const [description, setDescription] = useState(initial?.description ?? '')
  const [debit, setDebit] = useState(String(initial?.debit_account ?? kind.debit_account ?? ''))
  const [credit, setCredit] = useState(String(initial?.credit_account ?? kind.credit_account ?? ''))
  const [amountText, setAmountText] = useState(initial ? String(initial.amount).replace('.', ',') : '')
  const [reverse, setReverse] = useState(initial?.reverse_next_year ?? kind.reverse_next_year)
  const [error, setError] = useState<string | null>(null)

  const amount = parseAmount(amountText)
  const accountName = (value: string) => accounts.find((a) => a.account_number === Number(value))?.name

  // Vacation pay and inventory: the amount is the balance the account should have
  const balanceKey = kind.key === 'vacation_pay' ? '2920' : kind.key === 'inventory' ? '1460' : null
  const current = balanceKey ? (currentBalances[balanceKey] ?? 0) : 0
  const change = balanceKey && amount !== null ? amount - current : null

  const submit = () => {
    setError(null)
    if (!description.trim()) return setError('Skriv en beskrivning.')
    if (amount === null || amount < 0 || (amount === 0 && !kind.amount_is_balance))
      return setError('Ange ett belopp.')
    const d = Number(debit)
    const c = Number(credit)
    if (!d || !c) return setError('Ange båda kontona.')
    onSubmit({
      kind: kind.key,
      description: description.trim(),
      debit_account: d,
      credit_account: c,
      amount,
      reverse_next_year: reverse,
    })
  }

  const accountInput = (id: string, label: string, value: string, set: (v: string) => void) => (
    <div>
      <label className="label" htmlFor={id}>
        {label}
      </label>
      <input
        id={id}
        list="closing-accounts"
        inputMode="numeric"
        value={value}
        onChange={(e) => set(e.target.value.replace(/\D/g, '').slice(0, 4))}
        className="input w-full font-mono"
        placeholder="t.ex. 5010"
      />
      {value && <p className="mt-1 text-xs text-gray-600">{accountName(value) ?? 'Skapas om det saknas i kontoplanen'}</p>}
    </div>
  )

  const balanceSelect = (side: 'debit' | 'credit') => {
    const options = layout.balanceOptions ?? []
    const value = side === 'debit' ? debit : credit
    const set = side === 'debit' ? setDebit : setCredit
    return (
      <div>
        <label className="label" htmlFor={`balance-${side}`}>
          Balanskonto
        </label>
        <select id={`balance-${side}`} value={value} onChange={(e) => set(e.target.value)} className="input w-full bg-white">
          {options.map(([n, label]) => (
            <option key={n} value={n}>
              {label}
            </option>
          ))}
          {value && !options.some(([n]) => String(n) === value) && <option value={value}>{value}</option>}
        </select>
      </div>
    )
  }

  return (
    <SimpleDialog
      title={initial ? `Ändra: ${initial.description}` : kind.label}
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose} className="btn btn-secondary">
            Avbryt
          </button>
          <button type="button" onClick={submit} disabled={saving} className="btn btn-primary">
            {saving ? 'Sparar…' : 'Spara'}
          </button>
        </>
      }
    >
      <datalist id="closing-accounts">
        {accounts.map((a) => (
          <option key={a.id} value={a.account_number}>
            {a.account_number} {a.name}
          </option>
        ))}
      </datalist>
      <div className="space-y-4">
        <p className="text-sm text-gray-600">{kind.description}</p>
        <div>
          <label className="label" htmlFor="adj-description">
            Beskrivning
          </label>
          <input
            id="adj-description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className="input w-full"
            placeholder={kind.key === 'prepaid_expense' ? 'T.ex. Hyra januari, betald i december' : ''}
          />
        </div>

        {layout.pick === 'credit' && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {balanceSelect('debit')}
            {accountInput('adj-credit', layout.pickLabel!, credit, setCredit)}
          </div>
        )}
        {layout.pick === 'debit' && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {accountInput('adj-debit', layout.pickLabel!, debit, setDebit)}
            {balanceSelect('credit')}
          </div>
        )}
        {layout.pick === 'both' && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {accountInput('adj-debit', 'Debetkonto', debit, setDebit)}
            {accountInput('adj-credit', 'Kreditkonto', credit, setCredit)}
          </div>
        )}

        <div>
          <label className="label" htmlFor="adj-amount">
            {kind.key === 'vacation_pay'
              ? `Semesterlöneskuld per ${fiscalYearEnd}`
              : kind.key === 'inventory'
                ? `Lagrets värde per ${fiscalYearEnd} enligt inventeringen`
                : 'Belopp'}
          </label>
          <input
            id="adj-amount"
            inputMode="decimal"
            value={amountText}
            onChange={(e) => setAmountText(e.target.value)}
            className="input w-full font-mono"
            placeholder="0,00"
          />
          {balanceKey && (
            <p className="mt-1 text-sm text-gray-600">
              Bokfört nu: {formatAmount(current)} kr.
              {change !== null &&
                ` Bokslutet bokför ${change >= 0 ? 'en ökning' : 'en minskning'} på ${formatAmount(Math.abs(change))} kr`}
              {kind.key === 'vacation_pay' && change !== null &&
                ` plus sociala avgifter ${formatAmount(Math.abs(change) * socialFeeRate)} kr (${(socialFeeRate * 100).toLocaleString('sv-SE')} %)`}
              {change !== null && '.'}
            </p>
          )}
        </div>

        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={reverse} onChange={(e) => setReverse(e.target.checked)} className="h-4 w-4" />
          Återför {nextYearStart} (rekommenderas för förutbetalt och upplupet)
        </label>

        {error && (
          <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
            {error}
          </p>
        )}
      </div>
    </SimpleDialog>
  )
}
