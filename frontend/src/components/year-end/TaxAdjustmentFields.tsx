import { useEffect, useState } from 'react'
import type { ClosingTaxComputation, ClosingUpdateInput } from '@/types'
import { formatAmount, parseAmount } from '@/utils/format'

interface Props {
  kind: 'non_deductible' | 'tax_free'
  tax: ClosingTaxComputation
  onUpdate: (input: ClosingUpdateInput) => void
}

const TEXTS = {
  non_deductible: {
    none: 'Inga sådana konton har belopp i år.',
    hint: 'Till exempel representation, föreningsavgifter, böter och ränta på skattekontot som bokförts på andra konton.',
    label: 'Lägg till kostnader som inte är avdragsgilla',
  },
  tax_free: {
    none: 'Inga sådana konton har belopp i år.',
    hint: 'Till exempel ränta på skattekontot som bokförts på ett annat konto.',
    label: 'Lägg till intäkter som inte är skattepliktiga',
  },
}

/** What the accounts show, which may be left out, plus an amount of one's own. Shared by AB and enskild firma. */
export default function TaxAdjustmentFields({ kind, tax, onUpdate }: Props) {
  const texts = TEXTS[kind]
  const rows = tax[`${kind}_accounts`]
  const extra = tax[`${kind}_extra`]
  const shown = extra ? formatAmount(extra) : ''
  const [text, setText] = useState(shown)
  const [invalid, setInvalid] = useState(false)
  useEffect(() => setText(shown), [shown])

  const save = () => {
    if (text === shown) return setInvalid(false)
    const parsed = text.trim() === '' ? null : parseAmount(text)
    const bad = text.trim() !== '' && (parsed === null || parsed < 0)
    setInvalid(bad)
    if (!bad) onUpdate({ [`${kind}_extra`]: parsed })
  }

  const toggle = (accountNumber: number, included: boolean) => {
    const excluded = [...tax.non_deductible_accounts, ...tax.tax_free_accounts]
      .filter((a) => !a.included)
      .map((a) => a.account_number)
    onUpdate({
      excluded_tax_accounts: included ? excluded.filter((n) => n !== accountNumber) : [...excluded, accountNumber],
    })
  }

  const id = `tax-extra-${kind}`
  return (
    <div className="space-y-2 text-sm">
      {rows.length === 0 ? (
        <p className="text-gray-600">{texts.none}</p>
      ) : (
        <ul className="space-y-1">
          {rows.map((a) => (
            <li key={a.account_number}>
              <label className="flex items-start gap-2 text-gray-700">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={a.included}
                  onChange={(e) => toggle(a.account_number, e.target.checked)}
                />
                <span>
                  {a.account_number} {a.name}: <span className="font-mono">{formatAmount(a.amount)}</span>
                </span>
              </label>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={id} className="text-gray-700">
          Lägg till
          <span className="sr-only">: {texts.label}</span>
        </label>
        <input
          id={id}
          inputMode="decimal"
          value={text}
          placeholder="0"
          aria-describedby={`${id}-hint`}
          aria-invalid={invalid}
          onChange={(e) => setText(e.target.value)}
          onBlur={save}
          onKeyDown={(e) => e.key === 'Enter' && save()}
          className="input w-32 py-1 text-right font-mono text-sm"
        />
        <span className="text-gray-700">kr</span>
      </div>
      <p id={`${id}-hint`} className={invalid ? 'text-red-700' : 'text-gray-600'}>
        {invalid ? 'Skriv ett belopp utan minustecken, till exempel 12 500.' : texts.hint}
      </p>
    </div>
  )
}
