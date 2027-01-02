import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  AlertCircle,
  ArrowLeft,
  Banknote,
  Bot,
  Building2,
  CheckCircle,
  FileText,
  Info,
  Pencil,
  Receipt,
  Wallet,
} from 'lucide-react'
import { proposalApi } from '@/services/api'
import type { Proposal, ProposalLine, ProposalStatus, ProposalStep } from '@/types'
import DocumentPanel from '@/components/proposals/DocumentPanel'
import ProposalStepWindow from '@/components/proposals/ProposalStepWindow'
import { uploadFiles } from '@/components/proposals/files'
import SimpleDialog from '@/components/SimpleDialog'
import { useCompany } from '@/contexts/CompanyContext'
import { useToast } from '@/contexts/ToastContext'
import { getErrorMessage, type ApiErrorResponse } from '@/utils/errors'
import { formatAmountOre } from '@/utils/format'

const STATUS: Record<ProposalStatus, { label: string; color: string }> = {
  pending: { label: 'Väntar på dig', color: 'bg-amber-100 text-amber-800' },
  approved: { label: 'Godkänt', color: 'bg-green-100 text-green-800' },
  rejected: { label: 'Avslaget', color: 'bg-red-100 text-red-800' },
  withdrawn: { label: 'Tillbakadraget', color: 'bg-gray-100 text-gray-800' },
}

// Per kind of step: its picture, what approving does, and where the record is afterwards
const STEPS: Record<ProposalStep['kind'], { icon: typeof FileText; does: string; page?: (id: number) => string }> = {
  supplier: { icon: Building2, does: 'leverantören läggs upp', page: () => '/customers' },
  customer: { icon: Building2, does: 'kunden läggs upp', page: () => '/customers' },
  supplier_invoice: { icon: Receipt, does: 'fakturan registreras', page: (id) => `/supplier-invoices/${id}` },
  customer_invoice: { icon: Receipt, does: 'fakturan skapas', page: (id) => `/invoices/${id}` },
  expense: { icon: Wallet, does: 'utlägget registreras', page: (id) => `/expenses/${id}` },
  payment: { icon: Banknote, does: 'betalningen registreras' },
  verification: { icon: FileText, does: 'verifikationen bokförs', page: (id) => `/verifications/${id}` },
}

const ALL = ['', '', 'båda', 'alla tre', 'alla fyra', 'alla fem', 'alla sex']

function whatHappens(steps: ProposalStep[]): string {
  const booked = steps.filter((s) => s.kind === 'verification').length
  const does = [...new Set(steps.map((s) => STEPS[s.kind].does))].map((text) =>
    booked > 1 && text === STEPS.verification.does ? 'verifikationerna bokförs' : text
  )
  const list = does.length > 1 ? `${does.slice(0, -1).join(', ')} och ${does[does.length - 1]}` : does[0]
  const sentence = `${list[0].toUpperCase()}${list.slice(1)}.`
  return steps.length > 1 ? `${sentence} Går något steg fel görs inget av dem.` : sentence
}

const time = (utc: string) =>
  new Date(utc + 'Z').toLocaleString('sv-SE', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

function Posting({ lines }: { lines: ProposalLine[] }) {
  const sum = (side: 'debit' | 'credit') => lines.reduce((total, line) => total + line[side], 0)
  const amount = 'py-2 pl-3 text-right font-mono whitespace-nowrap align-top'
  return (
    <table className="min-w-full text-sm">
      <thead>
        <tr className="text-xs font-medium text-gray-500 border-b border-gray-200">
          <th className="py-2 text-left">Konto</th>
          <th className="py-2 pl-3 text-right">Debet</th>
          <th className="py-2 pl-3 text-right">Kredit</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-gray-100">
        {lines.map((line, index) => (
          <tr key={index}>
            <td className="py-2">
              <span className="font-mono">{line.account_number}</span> {line.account_name}
              {line.new_account && (
                <span className="ml-2 px-1.5 py-0.5 text-xs rounded bg-blue-100 text-blue-800 whitespace-nowrap">
                  Nytt konto
                </span>
              )}
            </td>
            <td className={amount}>{line.debit ? formatAmountOre(line.debit) : ''}</td>
            <td className={amount}>{line.credit ? formatAmountOre(line.credit) : ''}</td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr className="border-t border-gray-300 font-semibold">
          <td className="py-2">Summa</td>
          <td className={amount}>{formatAmountOre(sum('debit'))}</td>
          <td className={amount}>{formatAmountOre(sum('credit'))}</td>
        </tr>
      </tfoot>
    </table>
  )
}

/** One proposal: why, what would be booked and what it is based on. A person changes, approves or rejects it. */
export default function ProposalDetail({ onDecided }: { onDecided: () => void }) {
  const id = Number(useParams().proposalId)
  const { showToast, showMessage } = useToast()
  const { companies, selectedCompany, setSelectedCompany } = useCompany()
  const [proposal, setProposal] = useState<Proposal | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [openStep, setOpenStep] = useState<ProposalStep | null>(null)
  const [rejecting, setRejecting] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [uploading, setUploading] = useState(false)

  const load = useCallback(async () => {
    try {
      setProposal((await proposalApi.get(id)).data)
    } catch (err) {
      setError(getErrorMessage(err, 'Kunde inte hämta förslaget'))
    }
  }, [id])
  useEffect(() => {
    setProposal(null)
    setError(null)
    load()
  }, [load])

  // The link may come from a chat about another company than the one that is chosen here
  const companyId = proposal?.company_id
  useEffect(() => {
    if (companyId === undefined || companyId === selectedCompany?.id) return
    const company = companies.find((c) => c.id === companyId)
    if (company) setSelectedCompany(company)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when the proposal has been fetched, not when the user changes company
  }, [companyId, companies])

  const saved = useCallback(
    (changed: Proposal) => {
      setProposal(changed)
      setOpenStep(null)
      showToast('Sparat i förslaget')
    },
    [showToast]
  )
  const closeStep = useCallback(() => setOpenStep(null), [])
  const closeReject = useCallback(() => setRejecting(false), [])

  if (error) {
    return (
      <div className="text-center py-12">
        <p className="text-gray-600 mb-4">{error}</p>
        <Link to="/proposals" className="btn btn-secondary">
          Till förslagen
        </Link>
      </div>
    )
  }
  if (!proposal) return <div className="text-center py-12 text-gray-600">Laddar...</div>

  const { preview, status } = proposal
  const pending = status === 'pending'
  const many = preview.steps.length > 1

  const decide = async (action: () => Promise<{ data: Proposal }>, done: string, failed: string) => {
    setBusy(true)
    try {
      setProposal((await action()).data)
      setRejecting(false)
      showToast(done)
      onDecided()
    } catch (err) {
      showMessage(failed, getErrorMessage(err))
      // somebody else has decided, or the books have changed: show how it is now
      if ((err as ApiErrorResponse).response?.status !== undefined) load()
    } finally {
      setBusy(false)
    }
  }

  const upload = async (files: File[]) => {
    setUploading(true)
    const { ids, errors } = await uploadFiles(proposal.company_id, files)
    errors.forEach((text) => showToast(text, 'error'))
    if (ids.length) {
      const all = [...proposal.documents.map((d) => d.attachment_id), ...ids]
      try {
        setProposal((await proposalApi.update(id, { attachment_ids: all })).data)
      } catch (err) {
        showToast(getErrorMessage(err, 'Kunde inte koppla filen till förslaget'), 'error')
      }
    }
    setUploading(false)
  }

  const showDocuments = proposal.documents.length > 0 || proposal.needs_document
  const documentPanel = showDocuments && (
    <DocumentPanel
      documents={proposal.documents}
      caption={
        proposal.kind === 'customer_invoice' ? 'Bilaga till fakturan'
        : pending ? 'Blir underlag till verifikationen'
        : status === 'approved' ? 'Underlag till verifikationen'
        : 'Underlag'
      }
      onUpload={pending ? upload : undefined}
      uploading={uploading}
    />
  )

  const stepButton = (step: ProposalStep) => {
    const style = 'btn btn-secondary btn-sm inline-flex items-center flex-shrink-0'
    const page = step.record && STEPS[step.kind].page
    if (page) {
      return (
        <Link to={page(step.record!.id)} className={style}>
          Öppna
        </Link>
      )
    }
    if (!pending) return null
    return (
      <button type="button" onClick={() => setOpenStep(step)} className={style}>
        {step.edit ? (
          <>
            <Pencil className="w-3.5 h-3.5 mr-1.5" />
            Öppna
          </>
        ) : (
          'Visa'
        )}
      </button>
    )
  }

  return (
    <div className={pending ? 'pb-20 md:pb-0' : ''}>
      <div className="mb-4 md:mb-6 flex items-start justify-between gap-4">
        <div className="flex items-start gap-3 md:gap-4 min-w-0">
          <Link to="/proposals" title="Till förslagen" className="text-gray-600 hover:text-gray-900 mt-0.5 md:mt-1.5">
            <ArrowLeft className="w-6 h-6" />
          </Link>
          <div className="min-w-0">
            <h1 className="text-xl md:text-3xl font-bold leading-tight break-words">{proposal.title}</h1>
            <p className="text-sm md:text-base text-gray-600 mt-1">
              Förslag #{proposal.id}, {proposal.transaction_date},{' '}
              <span className="whitespace-nowrap">{formatAmountOre(proposal.amount)} kr</span>
            </p>
          </div>
        </div>
        <span
          className={`${pending ? 'hidden md:block' : ''} px-3 py-1 rounded-full text-sm font-semibold whitespace-nowrap ${STATUS[status].color}`}
        >
          {STATUS[status].label}
        </span>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-5 gap-4 md:gap-6 items-start">
        <div className={`${showDocuments ? 'lg:col-span-3' : 'lg:col-span-4'} space-y-4 md:space-y-6 min-w-0`}>
          {preview.problem && pending && (
            <div className="p-4 bg-red-50 border border-red-200 rounded-lg flex items-start gap-3">
              <AlertCircle className="w-6 h-6 text-red-600 flex-shrink-0" />
              <div className="text-sm">
                <p className="font-semibold text-red-900">Förslaget går inte att bokföra som det är nu</p>
                <p className="text-red-900 mt-1">{preview.problem}</p>
              </div>
            </div>
          )}

          {!pending && proposal.decided_at && (
            <div className="p-4 bg-white border border-gray-200 rounded-lg text-sm">
              <p className="text-gray-900">
                {STATUS[status].label} av <span className="font-semibold">{proposal.decided_by_name ?? 'okänd'}</span>,{' '}
                {time(proposal.decided_at)}
                {proposal.verifications.length > 0 && <>, bokfört som {proposal.verifications.map((v) => v.number).join(', ')}</>}
              </p>
              {proposal.decision_note && <p className="text-gray-700 mt-1">{proposal.decision_note}</p>}
            </div>
          )}

          <div className="p-4 bg-primary-50 border border-primary-200 rounded-lg flex items-start gap-3">
            <Bot className="w-6 h-6 text-primary-600 flex-shrink-0 mt-0.5" />
            <div className="text-sm">
              <p className="text-gray-600">
                <span className="font-semibold text-gray-900">{proposal.created_by_name ?? 'Okänd'}</span>,{' '}
                {time(proposal.created_at)}
              </p>
              <p className="text-gray-900 mt-1 whitespace-pre-line">{proposal.reason}</p>
              {proposal.edited_at && (
                <p className="text-gray-600 mt-2">
                  Ändrat av {proposal.edited_by_name ?? 'okänd'}, {time(proposal.edited_at)}
                </p>
              )}
            </div>
          </div>

          <div className="lg:hidden">{documentPanel}</div>

          <div className="card !p-0 divide-y divide-gray-200">
            {preview.steps.map((step, index) => {
              const Icon = STEPS[step.kind].icon
              return (
                <div key={index} className="p-4 md:p-5">
                  <div className="flex items-start gap-3">
                    <div className="w-9 h-9 rounded-full bg-gray-100 flex items-center justify-center flex-shrink-0">
                      <Icon className="w-5 h-5 text-gray-600" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="text-sm text-gray-500">
                        {many ? `${index + 1}. ` : ''}
                        {step.title}
                        {step.number && ` ${step.number}`}
                      </p>
                      <p className="font-semibold text-gray-900 break-words">{step.lead}</p>
                      <dl className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-sm">
                        {step.facts.map(({ label, value }) => (
                          <div key={label} className="flex gap-1.5">
                            <dt className="text-gray-500 whitespace-nowrap">{label}</dt>
                            <dd className="text-gray-900">{value}</dd>
                          </div>
                        ))}
                      </dl>
                    </div>
                    {stepButton(step)}
                  </div>
                  {step.lines && (
                    <div className="mt-3 md:ml-12">
                      <Posting lines={step.lines} />
                    </div>
                  )}
                </div>
              )
            })}
            {preview.notes.length > 0 && (
              <ul className="p-4 md:px-5 space-y-1 text-sm text-gray-600">
                {preview.notes.map((text) => (
                  <li key={text} className="flex items-start">
                    <Info className="w-4 h-4 mr-1.5 mt-0.5 text-blue-600 flex-shrink-0" />
                    {text}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className={`grid grid-cols-1 ${preview.vat ? 'md:grid-cols-2' : ''} gap-4 md:gap-6`}>
            {preview.vat && (
              <div className="card !p-4 md:!p-5">
                <h2 className="font-bold mb-2">Så syns köpet i momsdeklarationen</h2>
                <dl className="text-sm space-y-1.5">
                  {preview.vat.boxes.map(({ box, label, amount }) => (
                    <div key={box} className="flex justify-between gap-3">
                      <dt>
                        Ruta {box}, {label}
                      </dt>
                      <dd className="font-mono whitespace-nowrap">{formatAmountOre(amount)}</dd>
                    </div>
                  ))}
                  <div className="flex justify-between gap-3 pt-1.5 border-t border-gray-200 font-semibold">
                    <dt>Moms att betala för köpet</dt>
                    <dd className="font-mono whitespace-nowrap">{formatAmountOre(preview.vat.to_pay)}</dd>
                  </div>
                </dl>
              </div>
            )}
            <div className="card !p-4 md:!p-5">
              <h2 className="font-bold mb-2">Kontroller</h2>
              <ul className={`text-sm grid gap-y-1.5 gap-x-6 ${preview.vat ? '' : 'md:grid-cols-2'}`}>
                {preview.checks.map(({ ok, text }) => (
                  <li
                    key={text}
                    className={`flex items-start ${ok ? '' : `text-amber-800 font-medium ${preview.vat ? '' : 'md:col-span-2'}`}`}
                  >
                    {ok ? (
                      <CheckCircle className="w-4 h-4 mr-2 mt-0.5 text-green-600 flex-shrink-0" />
                    ) : (
                      <AlertCircle className="w-4 h-4 mr-2 mt-0.5 text-amber-600 flex-shrink-0" />
                    )}
                    {text}
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {pending && (
            <div className="fixed md:static inset-x-0 bottom-0 z-10 p-3 md:p-5 bg-white border-t md:border md:border-gray-200 md:rounded-lg md:shadow flex items-center gap-3">
              <p className="hidden md:block flex-1 text-sm text-gray-600">{whatHappens(preview.steps)}</p>
              <button
                type="button"
                onClick={() => setRejecting(true)}
                disabled={busy}
                className="btn btn-secondary flex-1 md:flex-none"
              >
                Avslå
              </button>
              <button
                type="button"
                onClick={() =>
                  decide(() => proposalApi.approve(id, preview.fingerprint), 'Förslaget är godkänt och bokfört', 'Förslaget kunde inte godkännas')
                }
                disabled={busy || !!preview.problem}
                className="btn btn-primary flex-1 md:flex-none whitespace-nowrap"
              >
                {many ? `Godkänn ${ALL[preview.steps.length] ?? 'allt'}` : 'Godkänn'}
              </button>
            </div>
          )}
        </div>

        {showDocuments && <div className="hidden lg:block lg:col-span-2 sticky top-0">{documentPanel}</div>}
      </div>

      {openStep && (
        <ProposalStepWindow proposal={proposal} step={openStep} onClose={closeStep} onSaved={saved} />
      )}

      {rejecting && (
        <SimpleDialog
          title="Avslå förslaget"
          onClose={closeReject}
          footer={
            <>
              <button type="button" onClick={closeReject} className="btn btn-secondary">
                Avbryt
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => decide(() => proposalApi.reject(id, note.trim() || undefined), 'Förslaget är avslaget', 'Förslaget kunde inte avslås')}
                className="btn btn-danger"
              >
                Avslå
              </button>
            </>
          }
        >
          <label htmlFor="reject-note" className="label">
            Vad är fel?
          </label>
          <textarea
            id="reject-note"
            rows={3}
            maxLength={1000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            className="input w-full"
            placeholder="Till exempel: Det är ett privat köp."
          />
          <p className="text-sm text-gray-600 mt-2">Valfritt. AI:n kan läsa det och lägga ett bättre förslag.</p>
        </SimpleDialog>
      )}
    </div>
  )
}
