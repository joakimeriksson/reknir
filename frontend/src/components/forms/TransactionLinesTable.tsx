import type { ReactNode } from 'react'
import { AlertCircle, CheckCircle, Trash2 } from 'lucide-react'
import type { Account, TransactionLine } from '@/types'
import AccountCombobox from '@/components/forms/AccountCombobox'

type Side = 'debit' | 'credit'

// A line as the table edits it: an amount may be the text being typed
export type EditableLine = Omit<TransactionLine, 'debit' | 'credit'> & {
  debit: number | string
  credit: number | string
}

export interface TransactionLinesTableProps {
  lines: EditableLine[]
  accounts: Account[]
  onUpdate: (index: number, field: string, value: string | number) => void
  // Without onAdd there is no "Lägg till rad"; without onRemove no Åtgärd column
  onAdd?: () => void
  onRemove?: (index: number) => void
  // A booked verification: accounts shown locked, amounts read-only
  disabled?: boolean
  showDescription?: boolean
  // The accounts a row may use (default: all)
  accountsFor?: (index: number) => Account[]
  // false: the row's account is fixed and shown as text
  isAccountEditable?: (index: number) => boolean
  // false: the amount is shown as text, e.g. when it follows another row
  isCellEditable?: (index: number, side: Side) => boolean
  // Help shown under the account
  rowHint?: (index: number) => ReactNode
  title?: string
}

const amountText = (v: number) => v.toLocaleString('sv-SE', { minimumFractionDigits: 0, maximumFractionDigits: 2 })

/** The verification form's lines: Konto, Beskrivning, Debet, Kredit, totals and "I balans". */
export default function TransactionLinesTable({
  lines,
  accounts,
  onUpdate,
  onAdd,
  onRemove,
  disabled = false,
  showDescription = true,
  accountsFor,
  isAccountEditable,
  isCellEditable,
  rowHint,
  title = 'Transaktionsrader',
}: TransactionLinesTableProps) {
  const totalDebit = lines.reduce((sum, line) => sum + (Number(line.debit) || 0), 0)
  const totalCredit = lines.reduce((sum, line) => sum + (Number(line.credit) || 0), 0)
  const isBalanced = Math.abs(totalDebit - totalCredit) < 0.01
  const showActions = !!onRemove && !disabled
  const columns = 3 + (showDescription ? 1 : 0) + (showActions ? 1 : 0)

  const accountCell = (line: EditableLine, index: number) => {
    const list = accountsFor?.(index) ?? accounts
    if (disabled) {
      const accountExists = accounts.find(a => a.id === line.account_id)
      const lineHasAccount = line.account_number && line.account_name
      return (
        <select
          value={line.account_id}
          className="w-full px-2 py-1 border border-gray-300 rounded text-sm"
          disabled
        >
          {!accountExists && lineHasAccount ? (
            <option value={line.account_id}>⚠ {line.account_number} - {line.account_name}</option>
          ) : (
            <option value={line.account_id}>
              {accountExists ? `${accountExists.account_number} - ${accountExists.name}` : 'Okänt konto'}
            </option>
          )}
        </select>
      )
    }
    if (isAccountEditable && !isAccountEditable(index)) {
      const account = list.find(a => a.id === line.account_id)
      return (
        <div className="px-2 py-1 text-sm text-gray-900">
          <span className="font-mono">{account?.account_number ?? line.account_number}</span> -{' '}
          {account?.name ?? line.account_name}
        </div>
      )
    }
    return (
      <AccountCombobox
        accounts={list}
        value={line.account_id}
        onChange={(id) => onUpdate(index, 'account_id', id)}
      />
    )
  }

  const amountCell = (line: EditableLine, index: number, side: Side) => {
    const value = line[side]
    if (!disabled && isCellEditable && !isCellEditable(index, side)) {
      return (
        <div className="px-2 py-1 text-sm text-right font-mono text-gray-700">
          {Number(value) ? amountText(Number(value)) : ''}
        </div>
      )
    }
    return (
      <input
        type="number"
        step="1"
        min="0"
        value={value || ''}
        onChange={(e) => onUpdate(index, side, e.target.value)}
        className="w-full px-2 py-1 border border-gray-300 rounded text-sm text-right"
        disabled={disabled}
      />
    )
  }

  return (
    <div>
      <div className="flex justify-between items-center mb-2">
        <h3 className="text-lg font-medium">{title}</h3>
        {onAdd && (
          <button
            type="button"
            onClick={onAdd}
            className="text-sm text-primary-600 hover:text-primary-800"
            disabled={disabled}
          >
            + Lägg till rad
          </button>
        )}
      </div>

      {accounts.length === 0 && (
        <div className="mb-4 p-4 bg-yellow-50 border border-yellow-200 rounded">
          <p className="text-yellow-800 text-sm">
            ⚠️ Inga konton hittades. Kontrollera att BAS-kontoplanen är importerad.
          </p>
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="min-w-full border border-gray-200">
          <thead className="bg-gray-50">
            <tr>
              <th
                className={`px-4 py-2 text-left text-xs font-medium text-gray-500 ${showDescription ? 'w-2/5' : 'w-3/5'}`}
              >
                Konto *
              </th>
              {showDescription && (
                <th className="px-4 py-2 text-left text-xs font-medium text-gray-500 w-1/5">Beskrivning</th>
              )}
              <th className="px-4 py-2 text-right text-xs font-medium text-gray-500">Debet</th>
              <th className="px-4 py-2 text-right text-xs font-medium text-gray-500">Kredit</th>
              {showActions && (
                <th className="px-4 py-2 text-center text-xs font-medium text-gray-500">Åtgärd</th>
              )}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {lines.map((line, index) => {
              const hint = rowHint?.(index)
              return (
                <tr key={index}>
                  <td className="px-4 py-2">
                    {accountCell(line, index)}
                    {hint && <p className="mt-1 text-xs text-gray-500">{hint}</p>}
                  </td>
                  {showDescription && (
                    <td className="px-4 py-2">
                      <input
                        type="text"
                        value={line.description}
                        onChange={(e) => onUpdate(index, 'description', e.target.value)}
                        className="w-full px-2 py-1 border border-gray-300 rounded text-sm"
                        placeholder="Radtext (valfritt)"
                        disabled={disabled}
                      />
                    </td>
                  )}
                  <td className={hint ? 'px-4 py-2 align-top' : 'px-4 py-2'}>{amountCell(line, index, 'debit')}</td>
                  <td className={hint ? 'px-4 py-2 align-top' : 'px-4 py-2'}>{amountCell(line, index, 'credit')}</td>
                  {showActions && (
                    <td className="px-4 py-2 text-center">
                      <button
                        type="button"
                        onClick={() => onRemove!(index)}
                        className="text-red-600 hover:text-red-800 disabled:opacity-50"
                        disabled={lines.length <= 2}
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
          <tfoot className="bg-gray-50">
            <tr>
              <td colSpan={showDescription ? 2 : 1} className="px-4 py-2 text-right font-medium">Totalt:</td>
              <td className="px-4 py-2 text-right font-mono font-bold">{amountText(totalDebit)}</td>
              <td className="px-4 py-2 text-right font-mono font-bold">{amountText(totalCredit)}</td>
              {showActions && <td></td>}
            </tr>
            <tr>
              <td colSpan={columns} className="px-4 py-2 text-center">
                {isBalanced ? (
                  <span className="inline-flex items-center text-green-600 font-medium">
                    <CheckCircle className="w-4 h-4 mr-2" />
                    I balans
                  </span>
                ) : (
                  <span className="inline-flex items-center text-red-600 font-medium">
                    <AlertCircle className="w-4 h-4 mr-2" />
                    Ej i balans (skillnad: {amountText(Math.abs(totalDebit - totalCredit))})
                  </span>
                )}
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  )
}
