import { ReactNode, useEffect, useState } from 'react'
import type { ClosingTaxComputation, ClosingUpdateInput } from '@/types'
import { formatKr, parseAmount } from '@/utils/format'

interface Props {
  legend: ReactNode
  tax: ClosingTaxComputation
  onUpdate: (input: ClosingUpdateInput) => void
}

/** This year's periodiseringsfond: the largest possible, an own amount or none. */
export default function FundChoice({ legend, tax, onUpdate }: Props) {
  const custom = tax.allocation_choice === 'custom'
  const [text, setText] = useState('')
  useEffect(() => {
    if (custom) setText(String(tax.allocation).replace('.', ','))
  }, [custom, tax.allocation])

  return (
    <fieldset className="space-y-2">
      <legend className="font-medium text-gray-900">{legend}</legend>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="radio"
          name="pfond"
          checked={tax.allocation_choice === 'max'}
          onChange={() => onUpdate({ pfond_choice: 'max' })}
        />
        Största möjliga: {formatKr(tax.max_allocation)}
      </label>
      <label className="flex flex-wrap items-center gap-2 text-sm">
        <input
          type="radio"
          name="pfond"
          checked={custom}
          onChange={() => onUpdate({ pfond_choice: 'custom', pfond_amount: parseAmount(text) ?? tax.allocation })}
        />
        Annat belopp
        <input
          aria-label="Eget belopp till periodiseringsfond"
          inputMode="decimal"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onBlur={() => {
            const amount = parseAmount(text)
            if (amount !== null) onUpdate({ pfond_choice: 'custom', pfond_amount: amount })
          }}
          className="input w-32 py-1 text-right font-mono"
        />
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="radio"
          name="pfond"
          checked={tax.allocation_choice === 'none'}
          onChange={() => onUpdate({ pfond_choice: 'none' })}
        />
        Ingen avsättning
      </label>
    </fieldset>
  )
}
