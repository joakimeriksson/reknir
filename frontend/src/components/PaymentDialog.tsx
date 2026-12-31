import { useState } from 'react'
import SimpleDialog from '@/components/SimpleDialog'
import { invoiceApi, supplierInvoiceApi } from '@/services/api'
import type { Account } from '@/types'
import { useToast } from '@/contexts/ToastContext'
import { getErrorMessage } from '@/utils/errors'
import { formatAmountOre, parseAmount } from '@/utils/format'

interface PaymentDialogProps {
  kind: 'customer' | 'supplier'
  invoice: { id: number; total_amount: number; paid_amount: number }
  /** Number and name, so that it is clear which invoice it is */
  subtitle: string
  accounts: Account[]
  onClose: () => void
  onPaid: () => void | Promise<void>
}

const toOre = (amount: number) => Math.round(amount * 100) / 100
const kr = (amount: number) => `${formatAmountOre(amount)} kr`

/** Registers a payment of an invoice: all that is left, a part of it, or more than that. */
export default function PaymentDialog({ kind, invoice, subtitle, accounts, onClose, onPaid }: PaymentDialogProps) {
  const { showToast } = useToast()
  const left = toOre(invoice.total_amount - invoice.paid_amount)
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10))
  const [amountText, setAmountText] = useState(formatAmountOre(left))
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const customer = kind === 'customer'
  const parsed = parseAmount(amountText)
  const amount = parsed === null ? null : toOre(parsed)
  const tooMuch = amount === null ? 0 : toOre(amount - left)

  const submit = async () => {
    setError(null)
    if (!date) return setError('Ange betalningsdatum.')
    if (amount === null) return setError('Ange beloppet i siffror, till exempel 1 250,50.')
    if (amount <= 0) return setError('Beloppet måste vara större än noll.')
    const bank = accounts.find((a) => a.account_number === 1930)
    if (!bank) return setError('Bankkonto 1930 hittades inte. Lägg till konto 1930 (Företagskonto/Bankgiro) först.')

    setSaving(true)
    try {
      const payment = { paid_date: date, paid_amount: amount, bank_account_id: bank.id }
      await (customer ? invoiceApi.markPaid(invoice.id, payment) : supplierInvoiceApi.markPaid(invoice.id, payment))
    } catch (err) {
      setError(`Kunde inte markera som betald: ${getErrorMessage(err, 'Okänt fel')}`)
      setSaving(false)
      return
    }
    showToast(
      tooMuch < 0
        ? `Delbetalning på ${kr(amount)} har registrerats`
        : 'Fakturan har markerats som betald och en betalningsverifikation har skapats',
      'success'
    )
    onClose()
    await onPaid()
  }

  return (
    <SimpleDialog
      title={customer ? 'Markera faktura som betald' : 'Markera leverantörsfaktura som betald'}
      widthClass="max-w-md"
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose} disabled={saving} className="btn btn-secondary">
            Avbryt
          </button>
          <button type="button" onClick={submit} disabled={saving} className="btn btn-primary">
            {saving ? 'Sparar…' : 'Markera som betald'}
          </button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-gray-600">{subtitle}</p>

        <dl className="space-y-1 rounded-lg bg-gray-50 p-3 text-sm">
          <div className="flex justify-between">
            <dt className="text-gray-600">Fakturabelopp</dt>
            <dd>{kr(invoice.total_amount)}</dd>
          </div>
          <div className="flex justify-between">
            <dt className="text-gray-600">Redan betalt</dt>
            <dd>{kr(invoice.paid_amount)}</dd>
          </div>
          <div className="flex justify-between border-t pt-1 font-semibold">
            <dt className="text-gray-700">Återstår</dt>
            <dd className="text-primary-600">{kr(left)}</dd>
          </div>
        </dl>

        <div>
          <label className="label" htmlFor="payment-date">Betalningsdatum</label>
          <input id="payment-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} className="input w-full" />
        </div>

        <div>
          <label className="label" htmlFor="payment-amount">Betalt belopp (kr)</label>
          <input
            id="payment-amount"
            inputMode="decimal"
            value={amountText}
            onChange={(e) => {
              setAmountText(e.target.value)
              setError(null)
            }}
            className="input w-full"
          />
          <p className="mt-1 text-xs text-gray-500">Ändra om det betalade beloppet är ett annat än det som återstår.</p>
        </div>

        {amount !== null && amount > 0 && tooMuch < 0 && (
          <p className="rounded-lg bg-blue-50 p-3 text-sm text-blue-800">
            Delbetalning. Sedan återstår {kr(-tooMuch)}.
          </p>
        )}
        {tooMuch > 0 && (
          <p className="rounded-lg border border-yellow-200 bg-yellow-50 p-3 text-sm text-yellow-800">
            {customer
              ? `Kunden betalar ${kr(tooMuch)} för mycket. Det bokförs som en skuld till kunden på konto 2420.`
              : `Du betalar ${kr(tooMuch)} för mycket. Det bokförs som en fordran på leverantören på konto 1680.`}
          </p>
        )}
        {error && <p role="alert" className="rounded-lg bg-red-100 p-3 text-sm text-red-700">{error}</p>}
      </div>
    </SimpleDialog>
  )
}
