import { useState } from 'react'
import { AlertCircle, Info } from 'lucide-react'
import DraggableModal from '@/components/DraggableModal'
import TransactionLinesTable, { type EditableLine } from '@/components/forms/TransactionLinesTable'
import { ModalType } from '@/contexts/LayoutSettingsContext'
import type { Account, AdjustmentInput, AdjustmentKind, ClosingAdjustment, StockAccount } from '@/types'
import { formatKr, parseAmount } from '@/utils/format'

interface Props {
  kind: AdjustmentKind
  initial: ClosingAdjustment | null
  accounts: Account[]
  accountNames: Record<string, string>
  series: string
  fiscalYearEndDate: string // ISO, the date the closing books on
  fiscalYearEnd: string // the same date written out
  nextYearStart: string
  accrualHelp: string
  stockAccounts: StockAccount[]
  stockExemptUpTo: number | null
  otherAccounts: number[]
  socialFeeRate: number
  currentBalances: Record<string, number>
  saving: boolean
  onSubmit: (data: AdjustmentInput) => void
  onClose: () => void
}

type Range = [number, number][]

interface Layout {
  debitRange?: Range
  creditRange?: Range
  // suggested accounts that may be missing from the chart
  suggestions?: number[]
  help: string
  debitHint?: string
  creditHint?: string
}

const COST: Range = [
  [4000, 7999],
  [8400, 8989],
]
const INCOME: Range = [
  [3000, 3999],
  [8000, 8399],
]
const PREPAID: Range = [[1700, 1799]]
const ACCRUED: Range = [[2900, 2999]]

// One dialog for every kind: which accounts each row may use, and the help text
const LAYOUT: Record<string, Layout> = {
  prepaid_expense: {
    debitRange: PREPAID,
    creditRange: COST,
    suggestions: [1710, 1730, 1790],
    help:
      'Debet: ett 17xx-konto där beloppet står över årsskiftet. Kredit: kostnadskontot där du bokförde ' +
      'betalningen, till exempel 5010 Lokalhyra.',
    debitHint: 'Står över årsskiftet',
    creditHint: 'Där betalningen bokfördes',
  },
  accrued_expense: {
    debitRange: COST,
    creditRange: ACCRUED,
    suggestions: [2990, 2960],
    help:
      'Debet: kostnadskontot som kostnaden hör till, till exempel 6540 IT-tjänster. Kredit: ett 29xx-konto ' +
      'där skulden står tills fakturan kommer.',
    debitHint: 'Kostnaden som hör till året',
    creditHint: 'Skulden till fakturan kommer',
  },
  prepaid_income: {
    debitRange: INCOME,
    creditRange: ACCRUED,
    suggestions: [2970, 2990],
    help:
      'Debet: intäktskontot där du bokförde betalningen från kunden. Kredit: ett 29xx-konto, oftast 2970, ' +
      'där beloppet står tills du levererar.',
    debitHint: 'Där betalningen bokfördes',
    creditHint: 'Står över årsskiftet',
  },
  accrued_income: {
    debitRange: PREPAID,
    creditRange: INCOME,
    suggestions: [1790, 1750],
    help:
      'Debet: ett 17xx-konto där fordran står tills du fakturerar. Kredit: intäktskontot som intäkten hör ' +
      'till.',
    debitHint: 'Står över årsskiftet',
    creditHint: 'Intäkten som hör till året',
  },
  vacation_pay: {
    help:
      'Ange hela semesterlöneskulden enligt din beräkning. Reknir bokför skillnaden mot det som redan står ' +
      'på 2920 och lägger till sociala avgifter.',
  },
  inventory: {
    help:
      'Du får dra av 3 % för varor som har tappat i värde (inkurans). Ange då 97 % av vad lagret kostade. Har du ' +
      'lagret på ett annat konto väljer du det på debetraden.',
    debitHint: 'Kontot där lagret är bokfört',
  },
  other: {
    debitRange: [[1000, 8989]],
    creditRange: [[1000, 8989]],
    help: 'Välj konto på båda raderna och skriv beloppet på debetraden. Kreditraden får samma belopp.',
  },
}

const PERIODISATIONS = ['prepaid_expense', 'accrued_expense', 'prepaid_income', 'accrued_income']

// Sociala avgifter on the vacation pay liability (VACATION_SOCIAL_FEE_ACCOUNTS in the backend)
const SOCIAL_FEE_ACCOUNTS = [7519, 2940] as const

const inRange = (n: number, range: Range | undefined) => !range || range.some(([lo, hi]) => n >= lo && n <= hi)

// Whole kronor, half away from zero like the backend
const roundKr = (v: number) => Math.sign(v) * Math.round(Math.abs(v))

const inputClass =
  'w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-transparent'

export default function AdjustmentDialog({
  kind,
  initial,
  accounts,
  accountNames,
  series,
  fiscalYearEndDate,
  fiscalYearEnd,
  nextYearStart,
  accrualHelp,
  stockAccounts,
  stockExemptUpTo,
  otherAccounts,
  socialFeeRate,
  currentBalances,
  saving,
  onSubmit,
  onClose,
}: Props) {
  const layout = LAYOUT[kind.key] ?? LAYOUT.other
  const [description, setDescription] = useState(initial?.description ?? '')
  const [debit, setDebit] = useState<number | null>(initial?.debit_account ?? kind.debit_account ?? null)
  const [credit, setCredit] = useState<number | null>(initial?.credit_account ?? kind.credit_account ?? null)
  const [amountText, setAmountText] = useState(initial ? String(Number(initial.amount)) : '')
  const [reverse, setReverse] = useState(initial?.reverse_next_year ?? kind.reverse_next_year)
  const [error, setError] = useState<string | null>(null)

  const amount = parseAmount(amountText)
  const isBalanceKind = kind.amount_is_balance
  const isStock = kind.key === 'inventory'
  const balanceKey = kind.key === 'vacation_pay' ? '2920' : isStock ? String(debit) : null
  const current = balanceKey ? (currentBalances[balanceKey] ?? 0) : 0

  const nameOf = (n: number): string =>
    accounts.find((a) => a.account_number === n)?.name ??
    accountNames[String(n)] ??
    (n === initial?.debit_account ? initial.debit_account_name : undefined) ??
    (n === initial?.credit_account ? initial.credit_account_name : undefined) ??
    `Konto ${n}`

  // The chart's accounts in a range, plus suggested or chosen accounts the chart lacks. Those get a
  // negative id here and are marked "nytt konto"; the closing adds them to the chart when it books.
  const options = (range: Range | undefined, extra: (number | null)[]): Account[] => {
    const inChart = accounts.filter((a) => inRange(a.account_number, range))
    const missing = [...new Set(extra.filter((n): n is number => !!n))]
      .filter((n) => !accounts.some((a) => a.account_number === n))
      .map((n) => ({ id: -n, account_number: n, name: `${nameOf(n)} (nytt konto)` }) as Account)
    return [...inChart, ...missing].sort((a, b) => a.account_number - b.account_number)
  }
  const idOf = (list: Account[], n: number | null) => list.find((a) => a.account_number === n)?.id ?? 0

  const suggestions = kind.key === 'other' ? otherAccounts : (layout.suggestions ?? [])
  const suggested = (range: Range | undefined) => suggestions.filter((n) => inRange(n, range))
  const debitOptions = options(layout.debitRange, [...suggested(layout.debitRange), debit])
  const creditOptions = options(layout.creditRange, [...suggested(layout.creditRange), credit])

  // The rows the closing books, worked out as the backend does (adjustment_lines)
  const balanceRows = (): { account: number; value: number }[] => {
    if (!debit || !credit) return []
    const change = amount === null ? 0 : amount - current
    const rows = [
      { account: debit, value: change },
      { account: credit, value: -change },
    ]
    if (kind.key === 'vacation_pay') {
      const social = roundKr(change * socialFeeRate)
      rows.push({ account: SOCIAL_FEE_ACCOUNTS[0], value: social }, { account: SOCIAL_FEE_ACCOUNTS[1], value: -social })
    }
    return rows
  }
  const fixedOptions = isBalanceKind ? options(undefined, balanceRows().map((r) => r.account)) : []
  const stockNumbers = stockAccounts.map((s) => s.account)
  const stockOptions = isStock ? options(stockNumbers.map((n) => [n, n]), stockNumbers) : []

  const lines: EditableLine[] = isBalanceKind
    ? balanceRows().map((r) => ({
        account_id: idOf(fixedOptions, r.account),
        description: '',
        debit: r.value > 0 ? r.value : 0,
        credit: r.value < 0 ? -r.value : 0,
      }))
    : [
        { account_id: idOf(debitOptions, debit), description: '', debit: amountText, credit: 0 },
        { account_id: idOf(creditOptions, credit), description: '', debit: 0, credit: amount ?? 0 },
      ]

  const updateLine = (index: number, field: string, value: string | number) => {
    if (field === 'account_id' && isStock) {
      const account = stockOptions.find((a) => a.id === Number(value))
      const pair = stockAccounts.find((s) => s.account === account?.account_number)
      if (pair) {
        setDebit(pair.account)
        setCredit(pair.change_account)
      }
    } else if (field === 'account_id') {
      const list = index === 0 ? debitOptions : creditOptions
      const account = list.find((a) => a.id === Number(value))
      if (account) (index === 0 ? setDebit : setCredit)(account.account_number)
    } else if (field === 'debit' && index === 0) {
      setAmountText(String(value))
    }
  }

  const submit = () => {
    setError(null)
    if (!description.trim()) return setError('Skriv en beskrivning.')
    if (amount === null || amount < 0 || (amount === 0 && !isBalanceKind)) return setError('Ange ett belopp.')
    if (!debit || !credit) return setError('Välj konto på båda raderna.')
    if (debit === credit) return setError('Debet- och kreditkonto måste vara olika.')
    onSubmit({
      kind: kind.key,
      description: description.trim(),
      debit_account: debit,
      credit_account: credit,
      amount,
      reverse_next_year: reverse,
    })
  }

  return (
    <DraggableModal
      modalType={ModalType.VERIFICATION}
      title={initial ? `Ändra: ${initial.description}` : kind.label}
      defaultWidth={900}
      defaultHeight={Math.min(window.innerHeight * 0.9, 720)}
      minWidth={600}
      minHeight={400}
      onClose={onClose}
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 text-gray-700 bg-gray-100 rounded-lg hover:bg-gray-200"
          >
            Avbryt
          </button>
          <button
            type="button"
            onClick={submit}
            disabled={saving}
            className="px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {saving ? 'Sparar...' : 'Spara'}
          </button>
        </>
      }
    >
      <div className="space-y-6">
        {error && (
          <div role="alert" className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded flex items-center">
            <AlertCircle className="w-5 h-5 mr-2" />
            {error}
          </div>
        )}

        {/* Help, in the style of the verification form's template box */}
        <div className="p-4 bg-blue-50 border border-blue-200 rounded-lg">
          <div className="flex items-center mb-2">
            <Info className="w-5 h-5 text-blue-600 mr-2" />
            <h3 className="font-medium text-blue-900">Så här gör du</h3>
          </div>
          <div className="space-y-2 text-sm text-blue-900">
            <p>{kind.description}</p>
            <p>{layout.help}</p>
            {PERIODISATIONS.includes(kind.key) && (
              <p className="text-blue-800">{accrualHelp}</p>
            )}
            {isStock && stockExemptUpTo !== null && (
              <p className="text-blue-800">
                Är lagret värt högst {formatKr(stockExemptUpTo)} behöver du inte ta upp det i ett förenklat årsbokslut.
                Ange då 0.
              </p>
            )}
            {isBalanceKind && (
              <div className="pt-1">
                <label className="block text-sm font-medium text-blue-900 mb-1" htmlFor="adj-amount">
                  {kind.key === 'vacation_pay'
                    ? `Semesterlöneskuld per ${fiscalYearEnd}`
                    : `Lagrets värde per ${fiscalYearEnd} enligt inventeringen`}
                </label>
                <div className="flex flex-wrap items-center gap-3">
                  <input
                    id="adj-amount"
                    type="number"
                    step="1"
                    min="0"
                    value={amountText}
                    onChange={(e) => setAmountText(e.target.value)}
                    className="w-48 px-2 py-1 border border-gray-300 rounded text-sm text-right bg-white"
                  />
                  <span className="text-blue-800">
                    Bokfört nu: {formatKr(current)}.{' '}
                    {amount !== null && amount === current ? 'Saldot stämmer redan.' : 'Bara skillnaden bokförs.'}
                  </span>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* The same fields as a verification; the closing decides series and date */}
        <div className="grid grid-cols-3 gap-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2" htmlFor="adj-series">
              Serie
            </label>
            <input id="adj-series" type="text" value={series} className={inputClass} disabled readOnly />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2" htmlFor="adj-date">
              Datum
            </label>
            <input id="adj-date" type="date" value={fiscalYearEndDate} className={inputClass} disabled readOnly />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2" htmlFor="adj-description">
              Beskrivning *
            </label>
            <input
              id="adj-description"
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className={inputClass}
              placeholder={kind.key === 'prepaid_expense' ? 't.ex. Hyra januari, betald i december' : ''}
            />
          </div>
        </div>

        <TransactionLinesTable
          lines={lines}
          accounts={accounts}
          onUpdate={updateLine}
          showDescription={false}
          accountsFor={(i) =>
            isStock && i === 0 ? stockOptions : isBalanceKind ? fixedOptions : i === 0 ? debitOptions : creditOptions
          }
          isAccountEditable={(i) => !isBalanceKind || (isStock && i === 0)}
          isCellEditable={(i, side) => !isBalanceKind && i === 0 && side === 'debit'}
          rowHint={(i) => (i === 0 ? layout.debitHint : i === 1 ? layout.creditHint : undefined)}
        />

        <label className="flex items-center gap-2 text-sm text-gray-700">
          <input type="checkbox" checked={reverse} onChange={(e) => setReverse(e.target.checked)} className="h-4 w-4" />
          Återförs {nextYearStart} med omvända rader
          {PERIODISATIONS.includes(kind.key) && <span className="text-gray-500">(rekommenderas)</span>}
        </label>
      </div>
    </DraggableModal>
  )
}
