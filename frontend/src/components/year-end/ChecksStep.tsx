import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, Info, XCircle } from 'lucide-react'
import { yearEndApi } from '@/services/api'
import { useToast } from '@/contexts/ToastContext'
import SimpleDialog from '@/components/SimpleDialog'
import type { ClosingCheck, ClosingChecks, ClosingOverview, ClosingReconciliation } from '@/types'
import { getErrorMessage } from '@/utils/errors'
import { formatAmount, formatAmountOre, parseAmount } from '@/utils/format'
import Chip from './Chip'
import StepFooter from './StepFooter'
import { longDate } from './helpers'

interface Props {
  overview: ClosingOverview
  onBack: () => void
  onNext: () => void
  onChanged: () => void
}

function plural(n: number, one: string, many: string) {
  return `${n} ${n === 1 ? one : many}`
}

export default function ChecksStep({ overview, onBack, onNext, onChanged }: Props) {
  const fyId = overview.fiscal_year.id
  const navigate = useNavigate()
  const { showToast, showMessage } = useToast()
  const [data, setData] = useState<ClosingChecks | null>(null)
  const [busy, setBusy] = useState(false)
  const [willCorrectVat, setWillCorrectVat] = useState(false)
  const [acknowledging, setAcknowledging] = useState<ClosingCheck | null>(null)

  const load = useCallback(async () => {
    try {
      const r = await yearEndApi.checks(fyId)
      setData(r.data)
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte köra kontrollerna'), 'error')
    }
  }, [fyId, showToast])

  useEffect(() => {
    load()
  }, [load])

  const run = async (action: () => Promise<unknown>, success: string, failed?: string) => {
    setBusy(true)
    try {
      await action()
      if (success) showToast(success, 'success')
      await load()
      onChanged()
    } catch (err) {
      if (failed) showMessage(failed, getErrorMessage(err))
      else showToast(getErrorMessage(err), 'error')
    } finally {
      setBusy(false)
    }
  }

  const doAction = (check: ClosingCheck) => {
    const action = check.action
    if (!action) return
    if (action.type === 'link' && action.to) navigate(action.to)
    else if (action.type === 'anchor' && action.to) document.getElementById(action.to)?.scrollIntoView({ behavior: 'smooth' })
    else if (action.type === 'cash_cutoff') document.getElementById('cash-cutoff')?.scrollIntoView({ behavior: 'smooth' })
    else if (action.type === 'carry_opening_balances')
      run(() => yearEndApi.carryOpeningBalances(fyId), 'Ingående balanser uppdaterade')
    else if (action.type === 'mark_closed' && action.fiscal_year_id) {
      if (window.confirm(`${action.label}? Gör det bara om bokslutet för året är gjort i ett annat program.`))
        run(() => yearEndApi.markClosed(action.fiscal_year_id!), 'Året är markerat som stängt')
    }
  }

  if (!data) return <p className="text-gray-500">Kontrollerar bokföringen…</p>

  const blocking = data.checks.filter((c) => c.severity === 'blocking')
  const warnings = data.checks.filter((c) => c.severity === 'warning')
  const ok = data.checks.filter((c) => c.severity === 'ok')
  const done = data.checklist.filter((i) => i.status !== 'open').length
  // the VAT belongs to a period that is already declared: that declaration must be corrected
  const vatAlreadyDeclared = data.cash_cutoff_locked && data.cash_cutoff.some((c) => Number(c.open_vat) !== 0)
  const end = longDate(overview.fiscal_year.end_date)

  return (
    <div className="space-y-6">
      <section className="card space-y-4" aria-labelledby="checks-title">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="checks-title" className="text-lg font-semibold text-gray-900">
            Kontroller av bokföringen
          </h2>
          <div className="flex flex-wrap gap-2">
            <Chip tone="green">{plural(data.counts.ok, 'godkänd', 'godkända')}</Chip>
            <Chip tone="amber">{plural(data.counts.warning + data.counts.acknowledged, 'varning', 'varningar')}</Chip>
            <Chip tone="red">{data.counts.blocking} stoppar</Chip>
          </div>
        </div>
        <p className="text-sm text-gray-700">
          Reknir har kontrollerat bokföringen för {overview.fiscal_year.label}. Röda punkter stoppar bokslutet tills de
          är åtgärdade. Gula punkter är varningar: kontrollera dem och kvittera om allt stämmer.
        </p>

        {blocking.map((c) => (
          <div key={c.code} className="rounded-md border border-red-200 bg-red-50 p-4">
            <div className="flex items-start gap-3">
              <XCircle className="mt-0.5 h-5 w-5 flex-shrink-0 text-red-600" aria-hidden="true" />
              <div className="space-y-2">
                <strong className="block text-red-900">{c.title}</strong>
                <p className="text-sm text-red-900">{c.detail}</p>
                {c.action && (
                  <button type="button" disabled={busy} onClick={() => doAction(c)} className="btn btn-secondary btn-sm">
                    {c.action.label}
                  </button>
                )}
              </div>
            </div>
          </div>
        ))}

        {warnings.map((c) => (
          <div key={c.code} className="rounded-md border border-amber-200 bg-amber-50 p-4">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 flex-shrink-0 text-amber-600" aria-hidden="true" />
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <strong className="text-amber-900">{c.title}</strong>
                  {c.acknowledged && <Chip tone="green">Kvitterad</Chip>}
                </div>
                <p className="text-sm text-amber-900">{c.detail}</p>
                {c.acknowledged ? (
                  <p className="text-sm text-gray-700">
                    ”{c.acknowledged.note}”{c.acknowledged.user ? ` – ${c.acknowledged.user}` : ''}{' '}
                    <button
                      type="button"
                      className="ml-1 font-medium text-primary-700 underline"
                      onClick={() => run(() => yearEndApi.removeAcknowledgement(fyId, c.code), 'Kvitteringen är borttagen')}
                    >
                      Ångra
                    </button>
                  </p>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {c.action && (
                      <button type="button" onClick={() => doAction(c)} className="btn btn-secondary btn-sm">
                        {c.action.label}
                      </button>
                    )}
                    <button type="button" onClick={() => setAcknowledging(c)} className="btn btn-secondary btn-sm">
                      Kvittera med förklaring
                    </button>
                  </div>
                )}
              </div>
            </div>
          </div>
        ))}

        {ok.length > 0 && (
          <div>
            <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-gray-600">Godkända kontroller</h3>
            <ul className="divide-y divide-gray-100">
              {ok.map((c) => (
                <li key={c.code} className="flex items-start gap-3 py-2">
                  <CheckCircle2 className="mt-0.5 h-5 w-5 flex-shrink-0 text-green-600" aria-hidden="true" />
                  <div>
                    <span className="block font-medium text-gray-900">{c.title}</span>
                    <span className="text-sm text-gray-600">{c.detail}</span>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {data.cash_cutoff.length > 0 && (
        <section id="cash-cutoff" className="card space-y-3" aria-labelledby="cutoff-title">
          <h2 id="cutoff-title" className="text-lg font-semibold text-gray-900">
            Kontantmetoden: obetalda fakturor vid årsskiftet
          </h2>
          <p className="text-sm text-gray-700">
            Med kontantmetoden bokförs fakturor när de betalas. Fakturor som var obetalda {end} ska ändå bokföras på{' '}
            {overview.fiscal_year.label}, och momsen ska med i momsdeklarationen för årets sista period. Gör det innan du
            lämnar den deklarationen.
          </p>
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
                <tr>
                  <th scope="col" className="px-3 py-2">Faktura</th>
                  <th scope="col" className="px-3 py-2">Fakturadatum</th>
                  <th scope="col" className="px-3 py-2 text-right">Obetalt inkl. moms</th>
                  <th scope="col" className="px-3 py-2 text-right">Varav moms</th>
                  <th scope="col" className="px-3 py-2">Betalning efter årsskiftet</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200">
                {data.cash_cutoff.map((c) => (
                  <tr key={`${c.kind}-${c.id}`}>
                    <th scope="row" className="px-3 py-2 text-left font-medium">{c.label}</th>
                    <td className="px-3 py-2">{c.invoice_date}</td>
                    <td className="px-3 py-2 text-right font-mono">{formatAmountOre(c.open_amount)}</td>
                    <td className="px-3 py-2 text-right font-mono">{formatAmountOre(c.open_vat)}</td>
                    <td className="px-3 py-2 text-gray-600">
                      {c.later_payments.length
                        ? c.later_payments.map((p) => `${p.date}: ${formatAmount(p.amount)} kr`).join(', ')
                        : '–'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-sm text-gray-600">
            Varje faktura bokförs som en egen verifikation på årets sista dag. När fakturorna betalas bokförs betalningen
            mot kundfordran och leverantörsskulden, inte som ny intäkt eller kostnad. En betalning som redan är bokförd
            som intäkt nästa år rättas automatiskt.
          </p>
          {vatAlreadyDeclared && (
            <div className="space-y-2 rounded-md border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
              <p>
                Perioden är låst, så momsdeklarationen är troligen redan lämnad. Momsen på fakturorna hör ändå till den
                perioden. Bokför dem här och lämna sedan en rättad momsdeklaration för perioden till Skatteverket.
              </p>
              <label className="flex items-start gap-2">
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={willCorrectVat}
                  onChange={(e) => setWillCorrectVat(e.target.checked)}
                />
                Jag lämnar en rättad momsdeklaration för årets sista period
              </label>
            </div>
          )}
          <button
            type="button"
            disabled={busy || (vatAlreadyDeclared && !willCorrectVat)}
            onClick={() =>
              run(
                () => yearEndApi.bookCashCutoff(fyId, vatAlreadyDeclared && willCorrectVat),
                'De obetalda fakturorna är bokförda',
                'De obetalda fakturorna kunde inte bokföras'
              )
            }
            className="btn btn-primary min-h-[44px]"
          >
            Bokför obetalda fakturor
          </button>
        </section>
      )}

      <section id="reconciliation" className="card space-y-3" aria-labelledby="reconciliation-title">
        <h2 id="reconciliation-title" className="text-lg font-semibold text-gray-900">
          Stäm av saldon per {end}
        </h2>
        <p className="text-sm text-gray-700">
          Skriv in saldot enligt bankens kontoutdrag och enligt skattekontot hos Skatteverket. Bankkontot måste stämma
          innan du kan slutföra bokslutet.
        </p>
        {data.reconciliations.length === 0 ? (
          <p className="text-sm text-gray-600">Inga bank- eller skattekonton har använts under året.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
                <tr>
                  <th scope="col" className="px-3 py-2">Konto</th>
                  <th scope="col" className="px-3 py-2 text-right">Bokfört saldo</th>
                  <th scope="col" className="px-3 py-2">Enligt underlag</th>
                  <th scope="col" className="px-3 py-2 text-right">Differens</th>
                  <th scope="col" className="px-3 py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200">
                {data.reconciliations.map((row) => (
                  <ReconciliationRow
                    key={row.account_number}
                    row={row}
                    onSave={(value) =>
                      run(() => yearEndApi.setReconciliation(fyId, row.account_number, value), '')
                    }
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="flex items-start gap-2 rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
          <Info className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
          <span>
            <strong>Tips:</strong> Kontoutdraget per {end} finns i internetbanken. Skattekontots saldo ser du när du
            loggar in på Skatteverkets e-tjänst Skattekonto.
          </span>
        </p>
      </section>

      <section className="card space-y-3" aria-labelledby="checklist-title">
        <div className="flex flex-wrap items-center gap-3">
          <h2 id="checklist-title" className="text-lg font-semibold text-gray-900">
            Checklista
          </h2>
          <Chip tone={done === data.checklist.length ? 'green' : 'gray'}>
            {done} av {data.checklist.length} genomgångna
          </Chip>
        </div>
        <p className="text-sm text-gray-700">
          Det här kan Reknir inte kontrollera själv. Gå igenom punkterna innan du slutför bokslutet.
        </p>
        <ul className="divide-y divide-gray-100">
          {data.checklist.map((item) => (
            <li key={item.key} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <div className="min-w-0 flex-1">
                <span className="block font-medium text-gray-900">{item.title}</span>
                {item.hint && <span className="block text-sm text-gray-600">{item.hint}</span>}
                {item.link && (
                  <button
                    type="button"
                    onClick={() => navigate(item.link!)}
                    className="text-sm font-medium text-primary-700 underline"
                  >
                    Öppna anläggningsregistret
                  </button>
                )}
              </div>
              <div className="flex gap-2" role="group" aria-label={item.title}>
                {(['done', 'not_applicable'] as const).map((status) => (
                  <button
                    key={status}
                    type="button"
                    aria-pressed={item.status === status}
                    onClick={() =>
                      run(
                        () => yearEndApi.setChecklistItem(fyId, item.key, item.status === status ? 'open' : status),
                        ''
                      )
                    }
                    className={`min-h-[40px] rounded-md border px-3 text-sm font-medium ${
                      item.status === status
                        ? 'border-primary-700 bg-primary-700 text-white'
                        : 'border-gray-300 bg-white text-gray-700 hover:bg-gray-50'
                    }`}
                  >
                    {status === 'done' ? 'Klar' : 'Ej tillämpligt'}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
      </section>

      <StepFooter onBack={onBack} onNext={onNext} nextLabel="Nästa: Justeringar" />

      {acknowledging && (
        <AcknowledgeDialog
          check={acknowledging}
          onClose={() => setAcknowledging(null)}
          onSubmit={(note) =>
            run(() => yearEndApi.acknowledge(fyId, acknowledging.code, note), 'Varningen är kvitterad').then(() =>
              setAcknowledging(null)
            )
          }
        />
      )}
    </div>
  )
}

function ReconciliationRow({ row, onSave }: { row: ClosingReconciliation; onSave: (value: number | null) => void }) {
  const [text, setText] = useState(row.statement_balance === null ? '' : formatAmountOre(row.statement_balance))
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    setText(row.statement_balance === null ? '' : formatAmountOre(row.statement_balance))
  }, [row.statement_balance])

  const save = () => {
    const value = text.trim() === '' ? null : parseAmount(text)
    if (text.trim() !== '' && value === null) {
      setError('Skriv ett belopp, till exempel 184 312,50')
      return
    }
    setError(null)
    if (value !== row.statement_balance) onSave(value)
  }
  const label = row.kind === 'tax_account' ? 'Saldo enligt skattekontot' : row.kind === 'cash' ? 'Saldo enligt kassaräkning' : 'Saldo enligt kontoutdrag'
  return (
    <tr>
      <th scope="row" className="px-3 py-2 text-left font-normal">
        <span className="block font-medium text-gray-900">
          {row.account_number} {row.name}
        </span>
        <span className="text-xs text-gray-500">{row.source}</span>
      </th>
      <td className="px-3 py-2 text-right font-mono">{formatAmountOre(row.ledger_balance)}</td>
      <td className="px-3 py-2">
        <label className="sr-only" htmlFor={`statement-${row.account_number}`}>
          {label}
        </label>
        <input
          id={`statement-${row.account_number}`}
          inputMode="decimal"
          value={text}
          placeholder="0,00"
          onChange={(e) => setText(e.target.value)}
          onBlur={save}
          onKeyDown={(e) => e.key === 'Enter' && save()}
          className="input w-40 text-right font-mono"
          aria-invalid={!!error}
        />
        {error && <span className="mt-1 block text-xs text-red-700">{error}</span>}
      </td>
      <td className="px-3 py-2 text-right font-mono">
        {row.difference === null ? '–' : formatAmountOre(row.difference)}
      </td>
      <td className="px-3 py-2">
        {row.status === 'ok' ? (
          <Chip tone="green">Stämmer</Chip>
        ) : row.status === 'differs' ? (
          <Chip tone={row.kind === 'tax_account' ? 'amber' : 'red'}>Stämmer inte</Chip>
        ) : (
          <Chip tone="gray">Ej ifyllt</Chip>
        )}
      </td>
    </tr>
  )
}

function AcknowledgeDialog({
  check,
  onClose,
  onSubmit,
}: {
  check: ClosingCheck
  onClose: () => void
  onSubmit: (note: string) => void
}) {
  const [note, setNote] = useState('')
  return (
    <SimpleDialog
      title="Kvittera varning"
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose} className="btn btn-secondary">
            Avbryt
          </button>
          <button type="button" disabled={!note.trim()} onClick={() => onSubmit(note.trim())} className="btn btn-primary">
            Kvittera
          </button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="font-medium text-gray-900">{check.title}</p>
        <p className="text-sm text-gray-700">{check.detail}</p>
        <label className="label" htmlFor="ack-note">
          Varför stämmer det ändå?
        </label>
        <textarea
          id="ack-note"
          rows={3}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          className="input w-full"
          placeholder="T.ex. Fakturan betalades i december men stängs först i januari."
        />
        <p className="text-xs text-gray-500">Förklaringen sparas med ditt namn och syns i granskningen.</p>
      </div>
    </SimpleDialog>
  )
}
