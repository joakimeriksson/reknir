import { useCallback, useEffect, useState } from 'react'
import { CheckCircle2, Download, Info, ShieldAlert } from 'lucide-react'
import { yearEndApi } from '@/services/api'
import { useToast } from '@/contexts/ToastContext'
import SimpleDialog from '@/components/SimpleDialog'
import type { ClosingOverview, ClosingPlan, Declaration } from '@/types'
import { getErrorMessage } from '@/utils/errors'
import { formatAmount, formatKr, parseAmount } from '@/utils/format'
import Chip from './Chip'
import PlanTable from './PlanTable'
import { longDate } from './helpers'

interface Props {
  overview: ClosingOverview
  onChanged: (overview: ClosingOverview) => void
}

function today(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export default function ClosedView({ overview, onChanged }: Props) {
  const fy = overview.fiscal_year
  const ab = overview.profile?.form === 'limited_company'
  const { showToast } = useToast()
  const [declaration, setDeclaration] = useState<Declaration | null>(null)
  const [plan, setPlan] = useState<ClosingPlan | null>(null)
  const [showR, setShowR] = useState(false)
  const [reopening, setReopening] = useState(false)
  const [reason, setReason] = useState('')
  const [dividendText, setDividendText] = useState('0')
  const [meetingDate, setMeetingDate] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    if (overview.status !== 'completed') return
    yearEndApi.declaration(fy.id).then((r) => setDeclaration(r.data)).catch(() => setDeclaration(null))
    yearEndApi.plan(fy.id).then((r) => setPlan(r.data)).catch(() => setPlan(null))
  }, [fy.id, overview.status])

  useEffect(() => {
    load()
  }, [load])

  const act = async (action: () => Promise<{ data: ClosingOverview | { overview: ClosingOverview } }>, ok: string) => {
    setBusy(true)
    try {
      const r = await action()
      const next = 'overview' in r.data ? r.data.overview : r.data
      showToast(ok, 'success')
      onChanged(next)
    } catch (err) {
      showToast(getErrorMessage(err, 'Något gick fel'), 'error')
    } finally {
      setBusy(false)
    }
  }

  const download = async (which: 'info' | 'blanketter') => {
    try {
      const r = await yearEndApi.sruFile(fy.id, which)
      const url = URL.createObjectURL(r.data as Blob)
      const a = document.createElement('a')
      a.href = url
      a.download = which === 'info' ? 'INFO.SRU' : 'BLANKETTER.SRU'
      a.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte skapa SRU-filen'), 'error')
    }
  }

  const deadline = (kind: string) => overview.deadlines.find((d) => d.kind === kind)
  const filedChip = (date: string | null) =>
    date ? <Chip tone="green">Inlämnad {longDate(date)}</Chip> : <Chip tone="gray">Ej inlämnad</Chip>
  const markFiled = (kind: 'declaration' | 'annual_report', date: string | null) =>
    act(() => yearEndApi.setFiled(fy.id, kind, date), date ? 'Markerad som inlämnad' : 'Markeringen är borttagen')

  if (overview.status === 'closed_elsewhere') {
    return (
      <section className="card space-y-3">
        <div className="flex items-center gap-3">
          <h2 className="text-lg font-semibold text-gray-900">Räkenskapsår {fy.label}</h2>
          <Chip tone="gray">Stängt i annat program</Chip>
        </div>
        <p className="text-sm text-gray-700">
          Bokslutet för {fy.label} gjordes i ett annat program. Året är stängt i Reknir så att nästa års bokslut kan göras
          här.
        </p>
        {overview.is_admin && overview.can_reopen && (
          <button type="button" className="btn btn-secondary" onClick={() => setReopening(true)}>
            Öppna {fy.label} igen…
          </button>
        )}
        {reopening && renderReopenDialog()}
      </section>
    )
  }

  function renderReopenDialog() {
    return (
      <SimpleDialog
        title={`Öppna ${fy.label} igen?`}
        onClose={() => setReopening(false)}
        footer={
          <>
            <button type="button" onClick={() => setReopening(false)} className="btn btn-secondary">
              Avbryt
            </button>
            <button
              type="button"
              disabled={!reason.trim() || busy}
              onClick={() =>
                act(() => yearEndApi.reopen(fy.id, reason.trim()), `${fy.label} är öppnat igen`).then(() =>
                  setReopening(false)
                )
              }
              className="btn btn-danger"
            >
              Öppna året igen
            </button>
          </>
        }
      >
        <div className="space-y-3 text-sm text-gray-700">
          {overview.status === 'closed_elsewhere' ? (
            <p>
              Året öppnas så att det går att bokföra och göra bokslut för det i Reknir. Inga verifikationer ändras. Är
              perioden låst under Företagsinställningar behöver låset också flyttas. Händelsen sparas med ditt namn och
              förklaringen.
            </p>
          ) : (
            <p>
              Bokslutets verifikationer rättas med motverifikationer i båda åren, så att inget raderas. Året öppnas och
              nästa års ingående balanser uppdateras. Händelsen sparas med ditt namn och förklaringen.
            </p>
          )}
          <label className="label" htmlFor="reopen-reason">
            Varför öppnas året igen?
          </label>
          <textarea
            id="reopen-reason"
            rows={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            className="input w-full"
            placeholder="T.ex. En leverantörsfaktura för december saknades."
          />
        </div>
      </SimpleDialog>
    )
  }

  const verificationRange =
    plan && plan.closing_entries.length
      ? `${plan.closing_entries[0].label}–${plan.closing_entries[plan.closing_entries.length - 1].label}`
      : ''
  const base = overview.appropriation_base
  const parsedDividend = parseAmount(dividendText)
  const dividendError =
    parsedDividend === null || parsedDividend < 0
      ? 'Skriv ett belopp, till exempel 50 000 eller 50 000,00. Skriv 0 om det inte blir någon utdelning.'
      : base && parsedDividend > 0 && parsedDividend > base.free_equity
        ? 'Utdelningen kan inte vara större än det fria egna kapitalet.'
        : null
  const dividend = parsedDividend ?? 0
  const rows = declaration?.blocks ?? []
  const page1 = rows.find((b) => b.form === 'INK2')
  const ink2s = rows.find((b) => b.form === 'INK2S')
  const ink2r = rows.find((b) => b.form === 'INK2R')
  const ne = rows.find((b) => b.form === 'NE')

  return (
    <div className="space-y-6">
      <div className="flex items-start gap-3 rounded-lg border border-green-200 bg-green-50 p-5 text-green-900">
        <CheckCircle2 className="mt-0.5 h-6 w-6 flex-shrink-0 text-green-600" aria-hidden="true" />
        <div>
          <h2 className="text-lg font-semibold">Bokslutet för {fy.label} är klart</h2>
          <p className="text-sm">
            Verifikationerna {verificationRange} är bokförda och året är låst. Ingående balanser och återföringar för nästa
            år är på plats.
            {overview.completed_at &&
              ` Slutfört ${longDate(overview.completed_at.slice(0, 10))}${overview.completed_by ? ` av ${overview.completed_by}` : ''}.`}
          </p>
        </div>
      </div>

      <section className="card space-y-4" aria-labelledby="next-steps-title">
        <h2 id="next-steps-title" className="text-lg font-semibold text-gray-900">
          Nästa steg
        </h2>
        <ol className="space-y-4">
          {ab && (
            <li className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <strong>1. Håll årsstämma</strong>
                {overview.appropriation_verification_id ? <Chip tone="green">Vinstdisposition bokförd</Chip> : null}
              </div>
              <p className="text-sm text-gray-700">
                Stämman fastställer resultat- och balansräkningen och bestämmer vad som händer med vinsten.
                {deadline('annual_meeting') && ` Senast ${longDate(deadline('annual_meeting')!.due)}.`}
              </p>
            </li>
          )}
          <li className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <strong>
                {ab ? '2. Lämna inkomstdeklaration 2 (INK2)' : '1. Lämna NE-bilagan med din inkomstdeklaration'}
              </strong>
              {filedChip(overview.declaration_filed_on)}
            </div>
            <p className="text-sm text-gray-700">
              Underlaget och SRU-filerna finns nedan.
              {deadline(ab ? 'ink2' : 'ne') && ` Senast ${longDate(deadline(ab ? 'ink2' : 'ne')!.due)}.`}
            </p>
            {overview.declaration_filed_on ? (
              overview.is_admin && (
                <button type="button" className="text-sm font-medium text-primary-700 underline" onClick={() => markFiled('declaration', null)}>
                  Ångra inlämnad
                </button>
              )
            ) : (
              <button type="button" disabled={busy} className="btn btn-secondary btn-sm" onClick={() => markFiled('declaration', today())}>
                Markera som inlämnad
              </button>
            )}
          </li>
          {ab && (
            <li className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <strong>3. Skicka årsredovisningen till Bolagsverket</strong>
                {filedChip(overview.annual_report_filed_on)}
              </div>
              <p className="text-sm text-gray-700">
                Årsredovisning enligt K2 kommer i en senare version av Reknir.
                {deadline('annual_report') && ` Senast ${longDate(deadline('annual_report')!.due)}.`}
              </p>
              {!overview.annual_report_filed_on && (
                <button type="button" disabled={busy} className="btn btn-secondary btn-sm" onClick={() => markFiled('annual_report', today())}>
                  Markera som inlämnad
                </button>
              )}
            </li>
          )}
        </ol>
        <p className="text-sm text-gray-600">När deklarationen eller årsredovisningen är markerad som inlämnad går året inte längre att öppna igen.</p>
      </section>

      {declaration && (
        <section className="card space-y-4" aria-labelledby="declaration-title">
          <h2 id="declaration-title" className="text-lg font-semibold text-gray-900">
            Deklarationsunderlag, {ab ? 'INK2' : 'NE-bilaga'}
          </h2>
          <p className="text-sm text-gray-600">Hämtat från bokslutet. Belopp i hela kronor.</p>
          {page1 && page1.fields.length > 0 && (
            <div className="flex flex-wrap items-baseline justify-between gap-2 rounded-md bg-gray-50 p-4">
              <span className="font-medium">
                INK2 punkt {page1.fields[0].row} {page1.fields[0].label}
              </span>
              <span className="font-mono text-2xl font-bold">{formatAmount(page1.fields[0].amount)}</span>
            </div>
          )}
          {[ink2s, ne].filter(Boolean).map((block) => (
            <FieldTable key={block!.form} title={block!.title} fields={block!.fields} />
          ))}
          {ink2r && (
            <div>
              <button type="button" className="text-sm font-medium text-primary-700 underline" onClick={() => setShowR(!showR)}>
                {showR ? 'Dölj' : 'Visa'} INK2R – räkenskapsschemat med resultat- och balansräkningen
              </button>
              {showR && <FieldTable title={ink2r.title} fields={ink2r.fields} />}
            </div>
          )}
          <div className="space-y-2">
            <h3 className="font-semibold text-gray-900">SRU-filer för Skatteverket</h3>
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn btn-secondary flex items-center gap-2" onClick={() => download('info')}>
                <Download className="h-4 w-4" aria-hidden="true" />
                INFO.SRU
              </button>
              <button type="button" className="btn btn-secondary flex items-center gap-2" onClick={() => download('blanketter')}>
                <Download className="h-4 w-4" aria-hidden="true" />
                BLANKETTER.SRU
              </button>
            </div>
            <p className="flex items-start gap-2 text-sm text-gray-600">
              <Info className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
              Ladda upp båda filerna i Skatteverkets e-tjänst Filöverföring och byt inte namn på dem. Det här är inte
              samma fil som momsrapporten under Rapporter.
            </p>
          </div>
        </section>
      )}

      {ab && base && (
        <section className="card space-y-3" aria-labelledby="appropriation-title">
          <h2 id="appropriation-title" className="text-lg font-semibold text-gray-900">
            Vinstdisposition
          </h2>
          {overview.appropriation_verification_id ? (
            <p className="text-sm text-gray-700">
              Bokförd efter årsstämman {overview.meeting_date ? longDate(overview.meeting_date) : ''}: utdelning{' '}
              {formatKr(overview.dividend)}.
            </p>
          ) : (
            <>
              <p className="text-sm text-gray-600">Fyll i efter årsstämman. Bokförs med stämmans datum.</p>
              <dl className="divide-y divide-gray-100 text-sm">
                <div className="flex justify-between py-2">
                  <dt>Balanserat resultat</dt>
                  <dd className="font-mono">{formatKr(base.retained)}</dd>
                </div>
                <div className="flex justify-between py-2">
                  <dt>Årets resultat</dt>
                  <dd className="font-mono">{formatKr(base.carried)}</dd>
                </div>
                <div className="flex justify-between py-2 font-semibold">
                  <dt>Till stämmans förfogande</dt>
                  <dd className="font-mono">{formatKr(base.free_equity)}</dd>
                </div>
              </dl>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="label" htmlFor="dividend">
                    Utdelning
                  </label>
                  <input
                    id="dividend"
                    inputMode="decimal"
                    value={dividendText}
                    onChange={(e) => setDividendText(e.target.value)}
                    className="input w-full font-mono"
                    aria-invalid={dividendError !== null}
                    aria-describedby={dividendError ? 'dividend-error' : undefined}
                  />
                  {dividendError && (
                    <p id="dividend-error" role="alert" className="mt-1 text-sm text-red-700">
                      {dividendError}
                    </p>
                  )}
                </div>
                <div>
                  <label className="label" htmlFor="meeting-date">
                    Stämmans datum
                  </label>
                  <input
                    id="meeting-date"
                    type="date"
                    value={meetingDate}
                    onChange={(e) => setMeetingDate(e.target.value)}
                    className="input w-full"
                  />
                </div>
              </div>
              {!dividendError && (
                <>
                  <p className="text-sm text-gray-700">Balanseras i ny räkning: {formatKr(base.free_equity - dividend)}.</p>
                  <p className="font-mono text-xs text-gray-600">
                    D 2098 {formatAmount(base.carried)} · K 2898 {formatAmount(dividend)} · K 2091 {formatAmount(base.carried - dividend)}
                  </p>
                </>
              )}
              <button
                type="button"
                disabled={busy || !meetingDate || dividendError !== null}
                onClick={() =>
                  act(() => yearEndApi.appropriation(fy.id, meetingDate, dividend), 'Vinstdispositionen är bokförd')
                }
                className="btn btn-primary disabled:opacity-50"
              >
                Bokför vinstdisposition
              </button>
            </>
          )}
        </section>
      )}

      {plan && (
        <section className="card space-y-3" aria-labelledby="booked-title">
          <h2 id="booked-title" className="text-lg font-semibold text-gray-900">
            Bokslutets verifikationer
          </h2>
          <PlanTable entries={plan.closing_entries} caption="Bokförda bokslutsverifikationer" />
        </section>
      )}

      {overview.is_admin && (
        <section className="card space-y-3 border border-gray-200" aria-labelledby="reopen-title">
          <div className="flex items-center gap-2">
            <ShieldAlert className="h-5 w-5 text-gray-500" aria-hidden="true" />
            <h2 id="reopen-title" className="text-lg font-semibold text-gray-900">
              Öppna året igen
            </h2>
            <Chip tone="gray">Administratör</Chip>
          </div>
          <p className="text-sm text-gray-700">
            Har du hittat ett fel? Bokslutets verifikationer rättas med motverifikationer i båda åren, och du anger varför.
            Det går tills deklarationen eller årsredovisningen är markerad som inlämnad.
          </p>
          <button
            type="button"
            disabled={!overview.can_reopen}
            onClick={() => setReopening(true)}
            className="btn btn-outline-danger disabled:cursor-not-allowed disabled:opacity-50"
          >
            Öppna {fy.label} igen…
          </button>
        </section>
      )}

      {reopening && renderReopenDialog()}
    </div>
  )
}

function FieldTable({ title, fields }: { title: string; fields: Declaration['blocks'][number]['fields'] }) {
  return (
    <div className="overflow-x-auto">
      <h3 className="mb-2 font-semibold text-gray-900">{title}</h3>
      <table className="min-w-full text-sm">
        <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
          <tr>
            <th scope="col" className="px-3 py-2">Fält</th>
            <th scope="col" className="px-3 py-2">Benämning</th>
            <th scope="col" className="px-3 py-2 text-right">Belopp</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-200">
          {fields.map((f) => (
            <tr key={f.code}>
              <th scope="row" className="px-3 py-2 text-left font-mono font-medium">
                {f.row}
              </th>
              <td className="px-3 py-2">{f.label}</td>
              <td className="px-3 py-2 text-right font-mono">{formatAmount(f.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
