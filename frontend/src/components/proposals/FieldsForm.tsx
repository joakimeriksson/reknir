import { useState } from 'react'
import AccountCombobox from '@/components/forms/AccountCombobox'
import type { Account } from '@/types'
import { getErrorMessage } from '@/utils/errors'

export interface Field {
  name: string
  label: string
  type: 'text' | 'date' | 'money' | 'account'
  optional?: boolean
  hint?: string
}

type Values = Record<string, string | number | null | undefined>

interface FieldsFormProps {
  fields: Field[]
  values: Values
  accounts: Account[]
  submitLabel: string
  onSave: (values: Values) => Promise<void>
  onCancel: () => void
}

/** A form for the steps that have only a few values: a payment, an expense, a correction. */
export default function FieldsForm({ fields, values: initial, accounts, submitLabel, onSave, onCancel }: FieldsFormProps) {
  const [values, setValues] = useState<Values>(initial)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const set = (name: string, value: Values[string]) => setValues((all) => ({ ...all, [name]: value }))

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      const filled = fields.map(({ name, type }) => {
        const value = values[name]
        if (value === '' || value == null) return [name, null]
        return [name, type === 'money' ? Number(value) : value]
      })
      await onSave(Object.fromEntries(filled))
    } catch (err) {
      setError(getErrorMessage(err, 'Kunde inte spara'))
    } finally {
      setSaving(false)
    }
  }

  const box = 'w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500'
  return (
    <form onSubmit={submit}>
      {error && <div className="mb-4 p-3 bg-red-100 text-red-700 rounded">{error}</div>}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-6">
        {fields.map(({ name, label, type, optional, hint }) => (
          <div key={name}>
            <label htmlFor={`field-${name}`} className="block text-sm font-medium text-gray-700 mb-2">
              {label}
              {!optional && ' *'}
            </label>
            {type === 'account' ? (
              <AccountCombobox
                id={`field-${name}`}
                accounts={accounts}
                value={accounts.find((a) => a.account_number === Number(values[name]))?.id ?? 0}
                onChange={(id) => set(name, accounts.find((a) => a.id === id)?.account_number)}
                className={box}
              />
            ) : (
              <input
                id={`field-${name}`}
                type={type === 'money' ? 'number' : type}
                step={type === 'money' ? '0.01' : undefined}
                min={type === 'money' ? '0' : undefined}
                required={!optional}
                value={values[name] ?? ''}
                onChange={(e) => set(name, e.target.value)}
                className={box}
              />
            )}
            {hint && <p className="text-xs text-gray-500 mt-1">{hint}</p>}
          </div>
        ))}
      </div>
      <div className="flex justify-end gap-3">
        <button
          type="button"
          onClick={onCancel}
          className="px-4 py-2 text-gray-700 border border-gray-300 rounded-lg hover:bg-gray-50"
        >
          Avbryt
        </button>
        <button
          type="submit"
          disabled={saving}
          className="px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50"
        >
          {saving ? 'Sparar...' : submitLabel}
        </button>
      </div>
    </form>
  )
}
