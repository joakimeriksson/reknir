import { useState } from 'react'
import { customerApi, supplierApi } from '@/services/api'
import type { Customer, Supplier } from '@/types'
import { PaymentType } from '@/types'
import { getErrorMessage } from '@/utils/errors'

export type ContactKind = 'customer' | 'supplier'
export type ContactData = Omit<Supplier, 'id' | 'company_id' | 'active'>

export interface ContactFormProps {
  kind: ContactKind
  companyId: number
  contact?: Customer | Supplier | null // null = create new
  initialData?: Partial<Supplier>
  // Takes the filled in form instead of saving it in the register, e.g. to save it in a proposal
  onSave?: (data: ContactData) => Promise<void>
  submitLabel?: string
  onSuccess: () => void
  onCancel: () => void
}

/** The form for a customer or a supplier. A supplier also has how it is paid. */
export default function ContactForm({
  kind,
  companyId,
  contact,
  initialData,
  onSave,
  submitLabel,
  onSuccess,
  onCancel,
}: ContactFormProps) {
  const source: Partial<Supplier> | undefined = contact || initialData
  const swedish = kind === 'supplier' ? 'leverantör' : 'kund'
  const [formData, setFormData] = useState({
    name: source?.name || '',
    org_number: source?.org_number || '',
    contact_person: source?.contact_person || '',
    email: source?.email || '',
    phone: source?.phone || '',
    address: source?.address || '',
    postal_code: source?.postal_code || '',
    city: source?.city || '',
    country: source?.country || 'Sverige',
    payment_terms_days: source?.payment_terms_days ?? 30,
    payment_type: source?.payment_type || '' as PaymentType | '',
    bankgiro_number: source?.bankgiro_number || '',
    plusgiro_number: source?.plusgiro_number || '',
    clearing_number: source?.clearing_number || '',
    account_number: source?.account_number || '',
    iban: source?.iban || '',
    bic: source?.bic || '',
  })
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setError(null)

    // Empty strings become undefined, or null for what a supplier may have had before
    const data: ContactData = {
      name: formData.name,
      org_number: formData.org_number || undefined,
      contact_person: formData.contact_person || undefined,
      email: formData.email || undefined,
      phone: formData.phone || undefined,
      address: formData.address || undefined,
      postal_code: formData.postal_code || undefined,
      city: formData.city || undefined,
      country: formData.country,
      payment_terms_days: formData.payment_terms_days,
    }
    if (kind === 'supplier') {
      Object.assign(data, {
        payment_type: formData.payment_type || null,
        bankgiro_number: formData.bankgiro_number || null,
        plusgiro_number: formData.plusgiro_number || null,
        clearing_number: formData.clearing_number || null,
        account_number: formData.account_number || null,
        iban: formData.iban || null,
        bic: formData.bic || null,
      })
    }

    try {
      if (onSave) {
        await onSave(data)
        return
      }
      const api = kind === 'supplier' ? supplierApi : customerApi
      if (contact) await api.update(contact.id, data)
      else await api.create({ ...data, company_id: companyId })
      onSuccess()
    } catch (err) {
      console.error(`Failed to save ${kind}:`, err)
      setError(getErrorMessage(err, `Kunde inte ${contact ? 'uppdatera' : 'skapa'} ${swedish}`))
    } finally {
      setSaving(false)
    }
  }

  const label = submitLabel ?? (contact ? 'Uppdatera' : `Skapa ${swedish}`)

  return (
    <form onSubmit={handleSubmit}>
      {error && (
        <div className="mb-4 p-3 bg-red-100 text-red-700 rounded">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-6">
        <div className="md:col-span-2">
          <label className="block text-sm font-medium text-gray-700 mb-2">
            Namn *
          </label>
          <input
            type="text"
            value={formData.name}
            onChange={(e) => setFormData({ ...formData, name: e.target.value })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
            required
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">
            Org.nummer
          </label>
          <input
            type="text"
            value={formData.org_number}
            onChange={(e) => setFormData({ ...formData, org_number: e.target.value })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
            placeholder="XXXXXX-XXXX"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">
            Kontaktperson
          </label>
          <input
            type="text"
            value={formData.contact_person}
            onChange={(e) => setFormData({ ...formData, contact_person: e.target.value })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">
            E-post
          </label>
          <input
            type="email"
            value={formData.email}
            onChange={(e) => setFormData({ ...formData, email: e.target.value })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">
            Telefon
          </label>
          <input
            type="tel"
            value={formData.phone}
            onChange={(e) => setFormData({ ...formData, phone: e.target.value })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
          />
        </div>
        <div className="md:col-span-2">
          <label className="block text-sm font-medium text-gray-700 mb-2">
            Adress
          </label>
          <input
            type="text"
            value={formData.address}
            onChange={(e) => setFormData({ ...formData, address: e.target.value })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">
            Postnummer
          </label>
          <input
            type="text"
            value={formData.postal_code}
            onChange={(e) => setFormData({ ...formData, postal_code: e.target.value })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
            placeholder="123 45"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">
            Stad
          </label>
          <input
            type="text"
            value={formData.city}
            onChange={(e) => setFormData({ ...formData, city: e.target.value })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">
            Land
          </label>
          <input
            type="text"
            value={formData.country}
            onChange={(e) => setFormData({ ...formData, country: e.target.value })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">
            Betalningsvillkor (dagar)
          </label>
          <input
            type="number"
            value={formData.payment_terms_days}
            onChange={(e) => setFormData({ ...formData, payment_terms_days: parseInt(e.target.value) || 30 })}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
            min="0"
          />
        </div>

        {kind === 'supplier' && (
          <>
          <div className="md:col-span-2">
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Betalningstyp
            </label>
            <select
              value={formData.payment_type}
              onChange={(e) => setFormData({ ...formData, payment_type: e.target.value as PaymentType | '' })}
              className="w-full md:w-1/2 px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
            >
              <option value="">Välj betalningstyp...</option>
              <option value={PaymentType.BANKGIRO}>Bankgiro</option>
              <option value={PaymentType.PLUSGIRO}>Plusgiro</option>
              <option value={PaymentType.BANK_ACCOUNT}>Bankkonto</option>
            </select>
          </div>
          {formData.payment_type === PaymentType.BANKGIRO && (
            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-gray-700 mb-2">
                Bankgironummer
              </label>
              <input
                type="text"
                value={formData.bankgiro_number}
                onChange={(e) => setFormData({ ...formData, bankgiro_number: e.target.value })}
                className="w-full md:w-1/2 px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
                placeholder="t.ex. 123-4567"
              />
            </div>
          )}
          {formData.payment_type === PaymentType.PLUSGIRO && (
            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-gray-700 mb-2">
                Plusgironummer
              </label>
              <input
                type="text"
                value={formData.plusgiro_number}
                onChange={(e) => setFormData({ ...formData, plusgiro_number: e.target.value })}
                className="w-full md:w-1/2 px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
                placeholder="t.ex. 12 34 56-7"
              />
            </div>
          )}
          {formData.payment_type === PaymentType.BANK_ACCOUNT && (
            <>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Clearingnummer
                </label>
                <input
                  type="text"
                  value={formData.clearing_number}
                  onChange={(e) => setFormData({ ...formData, clearing_number: e.target.value })}
                  className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
                  placeholder="t.ex. 1234"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Kontonummer
                </label>
                <input
                  type="text"
                  value={formData.account_number}
                  onChange={(e) => setFormData({ ...formData, account_number: e.target.value })}
                  className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
                  placeholder="t.ex. 12 345 67"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  IBAN <span className="text-gray-400 text-xs">(valfritt)</span>
                </label>
                <input
                  type="text"
                  value={formData.iban}
                  onChange={(e) => setFormData({ ...formData, iban: e.target.value })}
                  className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
                  placeholder="t.ex. SE12 3456 7890 1234 5678 9012"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  BIC/SWIFT <span className="text-gray-400 text-xs">(valfritt)</span>
                </label>
                <input
                  type="text"
                  value={formData.bic}
                  onChange={(e) => setFormData({ ...formData, bic: e.target.value })}
                  className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary-500"
                  placeholder="t.ex. NDEASESS"
                />
              </div>
            </>
          )}
          </>
        )}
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
          {saving ? 'Sparar...' : label}
        </button>
      </div>
    </form>
  )
}
