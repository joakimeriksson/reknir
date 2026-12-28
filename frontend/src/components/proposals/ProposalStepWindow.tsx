import { useCallback, useEffect, useState } from 'react'
import { Bot } from 'lucide-react'
import { accountApi, customerApi, fiscalYearApi, proposalApi, supplierApi } from '@/services/api'
import { AccountType } from '@/types'
import type { Account, Customer, EntityAttachment, Proposal, ProposalStep, Supplier } from '@/types'
import DraggableModal from '@/components/DraggableModal'
import ContactForm from '@/components/forms/ContactForm'
import InvoiceForm from '@/components/forms/InvoiceForm'
import SupplierInvoiceForm from '@/components/forms/SupplierInvoiceForm'
import VerificationForm from '@/components/forms/VerificationForm'
import { ModalType } from '@/contexts/LayoutSettingsContext'
import { useAttachmentPreviewController } from '@/hooks/useAttachmentPreviewController'
import { getErrorMessage } from '@/utils/errors'
import FieldsForm, { type Field } from './FieldsForm'

const SAVE = 'Spara i förslaget'

// The supplier or customer that is added when the proposal is approved has no id yet
const NEW_CONTACT = -1

const PAYMENT_FIELDS: Field[] = [
  { name: 'payment_date', label: 'Betalningsdatum', type: 'date' },
  { name: 'account_number', label: 'Betalt från eller till konto', type: 'account' },
  { name: 'amount', label: 'Belopp', type: 'money', optional: true, hint: 'Lämna tomt för hela det som återstår.' },
  { name: 'reference', label: 'Referens', type: 'text', optional: true },
]
const EXPENSE_FIELDS: Field[] = [
  { name: 'employee_name', label: 'Vem har betalat', type: 'text' },
  { name: 'expense_date', label: 'Datum', type: 'date' },
  { name: 'description', label: 'Beskrivning', type: 'text' },
  { name: 'amount', label: 'Belopp inklusive moms', type: 'money' },
  { name: 'vat_amount', label: 'Varav moms', type: 'money' },
  { name: 'expense_account_number', label: 'Kostnadskonto', type: 'account' },
  { name: 'payable_account_number', label: 'Skuld till den som har betalat', type: 'account' },
]
const REVERSAL_FIELDS: Field[] = [
  { name: 'transaction_date', label: 'Datum för rättelsen', type: 'date' },
  { name: 'description', label: 'Beskrivning', type: 'text', optional: true },
]

interface ProposalStepWindowProps {
  proposal: Proposal
  step: ProposalStep
  onClose: () => void
  onSaved: (proposal: Proposal) => void
}

interface FormData {
  yearId: number
  accounts: Account[]
  contacts: (Customer | Supplier)[]
}

/** The chart of the year the proposal is booked in, with the accounts that approving it adds, and the register. */
function useFormData(proposal: Proposal, edit: ProposalStep['edit']) {
  const [data, setData] = useState<FormData | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    const load = async () => {
      const { company_id: companyId, transaction_date: day, payload, preview } = proposal
      const { data: years } = await fiscalYearApi.list(companyId)
      const year = years.find((y) => y.start_date <= day && day <= y.end_date)
      if (!year) throw new Error(`Det finns inget räkenskapsår för ${day}.`)
      const { data: accounts } = await accountApi.list(companyId, year.id)

      const names = new Map(preview.steps.flatMap((s) => s.lines ?? []).map((l) => [l.account_number, l.account_name]))
      const rows = [payload, payload.payment, ...(payload.lines ?? []), ...(payload.replacement?.lines ?? [])]
      const used = rows.flatMap((r) => [r?.account_number, r?.expense_account_number, r?.payable_account_number])
      const known = new Set(accounts.map((a) => a.account_number))
      for (const number of new Set<number>([...names.keys(), ...used.filter(Boolean)])) {
        if (known.has(number)) continue
        accounts.push({
          id: -number,
          company_id: companyId,
          fiscal_year_id: year.id,
          account_number: number,
          name: names.has(number) ? `${names.get(number)} (nytt)` : 'Nytt konto',
          account_type: AccountType.COST_GOODS, // not shown in these forms
          opening_balance: 0,
          current_balance: 0,
          active: true,
          is_bas_account: true,
        })
      }
      accounts.sort((a, b) => a.account_number - b.account_number)

      const contacts =
        edit === 'supplier_invoice' ? (await supplierApi.list(companyId)).data
        : edit === 'customer_invoice' ? (await customerApi.list(companyId)).data
        : []
      setData({ yearId: year.id, accounts, contacts })
    }
    load().catch((err) => setError(getErrorMessage(err, err.message || 'Kunde inte hämta uppgifterna')))
  }, [proposal, edit])
  return { data, error }
}

/** A step of a proposal, in the same form as when it is made by hand. Saving changes the proposal, not the books. */
export default function ProposalStepWindow({ proposal, step, onClose, onSaved }: ProposalStepWindowProps) {
  const { payload, company_id: companyId } = proposal
  const { data, error } = useFormData(proposal, step.edit)
  const [documents, setDocuments] = useState<number[]>(proposal.documents.map((d) => d.attachment_id))
  const [shown, setShown] = useState<EntityAttachment[]>([])

  const modalType =
    step.edit === 'supplier_invoice' ? ModalType.SUPPLIER_INVOICE
    : step.edit === 'customer_invoice' ? ModalType.INVOICE
    : ModalType.VERIFICATION
  const preview = useAttachmentPreviewController(shown, { modalType })
  const openPreview = (_: EntityAttachment, index: number) => preview.openPreview(index)

  // Errors are thrown to the form, which shows them and stays open
  const save = useCallback(
    async (changes: Proposal['payload'], attachmentIds?: number[]) => {
      const response = await proposalApi.update(proposal.id, {
        payload: { ...payload, ...changes },
        attachment_ids: attachmentIds,
      })
      onSaved(response.data)
    },
    [proposal.id, payload, onSaved]
  )

  if (!data && !error) return null
  const { yearId, accounts, contacts } = data ?? { yearId: 0, accounts: [], contacts: [] }
  const idOf = (number?: number | null) => accounts.find((a) => a.account_number === number)?.id
  const numberOf = (id?: number) => accounts.find((a) => a.id === id)?.account_number ?? null

  const footer = (props: { onSubmit: () => void; onCancel: () => void; isLoading: boolean; isValid: boolean }) => (
    <div className="flex justify-end gap-3 pt-4 border-t border-gray-200 bg-white">
      <button
        type="button"
        onClick={props.onCancel}
        className="px-4 py-2 text-gray-700 bg-gray-100 rounded-lg hover:bg-gray-200"
      >
        Avbryt
      </button>
      <button
        type="button"
        onClick={props.onSubmit}
        disabled={props.isLoading || !props.isValid}
        className="px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50"
      >
        {props.isLoading ? 'Sparar...' : SAVE}
      </button>
    </div>
  )
  const common = { companyId, accounts, onSuccess: onClose, onCancel: onClose, renderFooter: footer }

  const invoiceLines = (withUnit: boolean) =>
    payload.lines.map((line: Proposal['payload']) => ({
      description: line.description,
      quantity: Number(line.quantity),
      unit: withUnit ? line.unit : 'st',
      unit_price: Number(line.unit_price),
      vat_rate: Number(line.vat_rate),
      account_id: idOf(line.account_number),
    }))

  const simple = (fields: Field[], values: Proposal['payload'], onSave: (values: Proposal['payload']) => Promise<void>) => (
    <FieldsForm fields={fields} values={values} accounts={accounts} submitLabel={SAVE} onSave={onSave} onCancel={onClose} />
  )

  const form = () => {
    switch (step.edit) {
      case 'supplier':
      case 'customer': {
        const field = step.edit === 'supplier' ? 'new_supplier' : 'new_customer'
        return (
          <ContactForm
            kind={step.edit}
            companyId={companyId}
            initialData={payload[field]}
            submitLabel={SAVE}
            onSave={(contact) => save({ [field]: contact })}
            onSuccess={onClose}
            onCancel={onClose}
          />
        )
      }

      case 'supplier_invoice': {
        const added = payload.new_supplier && { ...payload.new_supplier, id: NEW_CONTACT }
        return (
          <SupplierInvoiceForm
            {...common}
            suppliers={[
              ...(added ? [{ ...added, name: `${added.name} (ny, läggs upp när förslaget godkänns)` }] : []),
              ...(contacts as Supplier[]),
            ]}
            initialData={{
              supplierId: payload.supplier_id ?? NEW_CONTACT,
              supplierInvoiceNumber: payload.supplier_invoice_number,
              invoiceDate: payload.invoice_date,
              dueDate: payload.due_date,
              ocrNumber: payload.ocr_number,
              reference: payload.reference,
              vatType: payload.vat_type,
              lines: invoiceLines(false),
              pendingAttachmentIds: documents,
            }}
            onSave={(data, attachmentIds) =>
              save(
                {
                  supplier_id: data.supplier_id === NEW_CONTACT ? null : data.supplier_id,
                  new_supplier: data.supplier_id === NEW_CONTACT ? payload.new_supplier : null,
                  supplier_invoice_number: data.supplier_invoice_number,
                  invoice_date: data.invoice_date,
                  due_date: data.due_date,
                  ocr_number: data.ocr_number ?? null,
                  reference: data.reference ?? null,
                  vat_type: data.vat_type,
                  lines: data.supplier_invoice_lines.map((line) => ({
                    description: line.description,
                    quantity: line.quantity,
                    unit_price: line.unit_price,
                    vat_rate: line.vat_rate,
                    account_number: numberOf(line.account_id),
                  })),
                },
                attachmentIds
              )
            }
            onAttachmentsChange={setShown}
            onAttachmentClick={openPreview}
          />
        )
      }

      case 'customer_invoice': {
        const added = payload.new_customer && { ...payload.new_customer, id: NEW_CONTACT }
        return (
          <InvoiceForm
            {...common}
            customers={[
              ...(added ? [{ ...added, name: `${added.name} (ny, läggs upp när förslaget godkänns)` }] : []),
              ...(contacts as Customer[]),
            ]}
            initialData={{
              customerId: payload.customer_id ?? NEW_CONTACT,
              invoiceDate: payload.invoice_date,
              dueDate: payload.due_date,
              reference: payload.reference,
              ourReference: payload.our_reference,
              message: payload.message,
              lines: invoiceLines(true),
            }}
            onSave={(data) =>
              save({
                customer_id: data.customer_id === NEW_CONTACT ? null : data.customer_id,
                new_customer: data.customer_id === NEW_CONTACT ? payload.new_customer : null,
                invoice_date: data.invoice_date,
                due_date: data.due_date,
                reference: data.reference || null,
                our_reference: data.our_reference || null,
                message: data.message || null,
                lines: data.invoice_lines.map(({ account_id, ...line }) => ({
                  ...line,
                  account_number: numberOf(account_id),
                })),
              })
            }
          />
        )
      }

      case 'verification': {
        // The corrected verification is part of the correction
        const isReplacement = proposal.kind === 'reversal'
        const verification = isReplacement ? payload.replacement : payload
        return (
          <VerificationForm
            {...common}
            fiscalYearId={yearId}
            initialData={{
              series: verification.series,
              transaction_date: verification.transaction_date,
              description: verification.description,
              lines: verification.lines.map((line: Proposal['payload']) => ({
                account_id: idOf(line.account_number) ?? 0,
                debit: Number(line.debit),
                credit: Number(line.credit),
                description: line.description,
              })),
            }}
            onSave={(data, attachmentIds) => {
              const changed = {
                series: data.series,
                transaction_date: data.transaction_date,
                description: data.description,
                lines: data.transaction_lines
                  .filter((line) => line.debit || line.credit)
                  .map((line) => ({
                    account_number: numberOf(line.account_id),
                    debit: line.debit,
                    credit: line.credit,
                    description: line.description || null,
                  })),
              }
              return save(isReplacement ? { replacement: changed } : changed, attachmentIds)
            }}
            pendingAttachmentIds={documents}
            onPendingAttachmentIdsChange={setDocuments}
            onAttachmentsChange={setShown}
            onAttachmentClick={openPreview}
          />
        )
      }

      case 'payment':
        // Either a payment of an invoice in the register, or of the supplier invoice in the same proposal
        return proposal.kind === 'payment'
          ? simple(PAYMENT_FIELDS, payload, save)
          : simple(PAYMENT_FIELDS.slice(0, 2), payload.payment, (payment) => save({ payment }))
      case 'expense':
        return simple(EXPENSE_FIELDS, payload, save)
      case 'reversal':
        return simple(REVERSAL_FIELDS, payload, save)

      default: {
        // Follows from the invoice or expense, so there is nothing to change here
        const facts = Object.fromEntries(step.facts.map((f) => [f.label, f.value]))
        return (
          <fieldset disabled className="h-full">
            <VerificationForm
              {...common}
              renderFooter={() => null}
              fiscalYearId={yearId}
              verification={{
                company_id: companyId,
                series: facts.Serie,
                transaction_date: facts.Datum,
                description: step.lead,
                transaction_lines: (step.lines ?? []).map((line) => ({
                  account_id: idOf(line.account_number) ?? 0,
                  debit: line.debit,
                  credit: line.credit,
                  description: line.description ?? '',
                })),
              }}
            />
          </fieldset>
        )
      }
    }
  }

  return (
    <DraggableModal
      modalType={modalType}
      title={step.title}
      defaultWidth={1024}
      defaultHeight={800}
      onClose={onClose}
      rightPanel={preview.pinnedPreview}
      canPin={preview.canPin}
      isPinned={preview.isPinned}
      onTogglePinned={shown.length ? preview.togglePinned : undefined}
      footer={
        step.edit ? undefined : (
          <button type="button" onClick={onClose} className="btn btn-secondary">
            Stäng
          </button>
        )
      }
    >
      <div className="h-full flex flex-col">
        <p className="mb-4 px-4 py-3 bg-primary-50 border border-primary-200 rounded-lg text-sm flex items-start">
          <Bot className="w-5 h-5 mr-2 text-primary-600 flex-shrink-0" />
          <span>
            {step.edit
              ? `Ifyllt av ${proposal.created_by_name ?? 'en AI'} i förslag #${proposal.id}. Det du ändrar sparas i förslaget. Inget bokförs förrän du godkänner det.`
              : 'Så här bokförs det. Verifikationen räknas fram från de andra stegen. Ändra dem om något är fel.'}
          </span>
        </p>
        <div className="flex-1 min-h-0">{error ? <p className="text-red-700">{error}</p> : form()}</div>
      </div>
      {preview.floatingPreview}
    </DraggableModal>
  )
}
