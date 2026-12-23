import { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2 } from 'lucide-react'
import { yearEndApi } from '@/services/api'
import { useToast } from '@/contexts/ToastContext'
import SimpleDialog from '@/components/SimpleDialog'
import type { ClosingOverview, ClosingPlan, ClosingSummary } from '@/types'
import { getErrorMessage } from '@/utils/errors'
import { formatKr } from '@/utils/format'
import StepFooter from './StepFooter'
import { longDate } from './helpers'

interface Props {
  overview: ClosingOverview
  onBack: () => void
  onCompleted: (overview: ClosingOverview) => void
}

export default function CompleteStep({ overview, onBack, onCompleted }: Props) {
  const fy = overview.fiscal_year
  const { showToast } = useToast()
  const [summary, setSummary] = useState<ClosingSummary | null>(null)
  const [plan, setPlan] = useState<ClosingPlan | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    Promise.all([yearEndApi.summary(fy.id), yearEndApi.plan(fy.id)])
      .then(([s, p]) => {
        setSummary(s.data)
        setPlan(p.data)
      })
      .catch((err) => showToast(getErrorMessage(err, 'Kunde inte läsa bokslutet'), 'error'))
  }, [fy.id, showToast])

  const complete = async () => {
    setBusy(true)
    try {
      const r = await yearEndApi.complete(fy.id)
      showToast(`Bokslutet för ${fy.label} är klart`, 'success')
      setConfirming(false)
      onCompleted(r.data.overview)
    } catch (err) {
      showToast(getErrorMessage(err, 'Bokslutet kunde inte slutföras'), 'error')
    } finally {
      setBusy(false)
    }
  }

  if (!summary || !plan) return <p className="text-gray-500">Laddar…</p>
  const ab = overview.profile?.books_income_tax
  const first = plan.closing_entries[0]?.label
  const last = plan.closing_entries[plan.closing_entries.length - 1]?.label
  const nextLabel = plan.next_year_label ?? 'Nästa år'
  const target = overview.profile?.form === 'sole_trader' ? '2010 Eget kapital' : '2098 Föregående års resultat'

  return (
    <div className="space-y-6">
      <section className="card space-y-4" aria-labelledby="complete-title">
        <h2 id="complete-title" className="text-lg font-semibold text-gray-900">
          {summary.can_complete ? 'Klart att slutföra' : 'Det här återstår'}
        </h2>
        <dl className="divide-y divide-gray-100 text-sm">
          <div className="flex justify-between py-2">
            <dt>Kontroller</dt>
            <dd>
              {summary.checks.ok} godkända
              {summary.checks.acknowledged > 0 && `, ${summary.checks.acknowledged} kvitterade`}
              {summary.checks.blocking > 0 && `, ${summary.checks.blocking} stoppar`}
              {summary.checks.warning > 0 && `, ${summary.checks.warning} varningar att kvittera`}
            </dd>
          </div>
          <div className="flex justify-between py-2">
            <dt>Checklista</dt>
            <dd>
              {summary.checklist.done} av {summary.checklist.total}
            </dd>
          </div>
          <div className="flex justify-between py-2">
            <dt>Avstämning bank och skattekonto</dt>
            <dd>{summary.reconciliation.ok ? 'Stämmer' : 'Inte klar'}</dd>
          </div>
          {ab && (
            <>
              <div className="flex justify-between py-2">
                <dt>Bolagsskatt</dt>
                <dd className="font-mono">{formatKr(summary.tax)}</dd>
              </div>
              <div className="flex justify-between py-2">
                <dt>Periodiseringsfond</dt>
                <dd className="font-mono">{formatKr(summary.allocation)}</dd>
              </div>
            </>
          )}
          <div className="flex justify-between py-2 font-semibold">
            <dt>Årets resultat</dt>
            <dd className="font-mono">{formatKr(summary.final_result)}</dd>
          </div>
        </dl>

        {!summary.can_complete && (
          <div className="flex items-start gap-3 rounded-md border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
            <AlertTriangle className="mt-0.5 h-5 w-5 flex-shrink-0 text-amber-600" aria-hidden="true" />
            <ul className="list-disc space-y-1 pl-4">
              {summary.blocking.map((t) => (
                <li key={t}>{t}</li>
              ))}
              {summary.warnings.map((t) => (
                <li key={t}>Kvittera: {t}</li>
              ))}
              {summary.open_checklist.map((t) => (
                <li key={t}>Checklistan: {t}</li>
              ))}
            </ul>
          </div>
        )}

        <button
          type="button"
          disabled={!summary.can_complete}
          onClick={() => {
            setChecked(false)
            setConfirming(true)
          }}
          className="btn btn-primary min-h-[44px] text-base disabled:cursor-not-allowed disabled:opacity-50"
        >
          Slutför bokslut…
        </button>
      </section>

      <StepFooter onBack={onBack} note="" />

      {confirming && (
        <SimpleDialog
          title={`Slutför bokslut ${fy.label}?`}
          onClose={() => setConfirming(false)}
          footer={
            <>
              <button type="button" onClick={() => setConfirming(false)} className="btn btn-secondary">
                Avbryt
              </button>
              <button type="button" disabled={!checked || busy} onClick={complete} className="btn btn-primary">
                {busy ? 'Bokför…' : 'Slutför bokslut'}
              </button>
            </>
          }
        >
          <div className="space-y-4 text-sm text-gray-700">
            <p>Det här händer när du slutför:</p>
            <ol className="list-decimal space-y-2 pl-5">
              <li>
                Bokslutets {plan.closing_entries.length} verifikationer
                {first && last ? ` (${first}–${last})` : ''} bokförs, daterade {longDate(fy.end_date)}.
              </li>
              <li>{fy.label} stängs och låses. Inget mer kan bokföras på året.</li>
              <li>
                {nextLabel} skapas om det saknas och får ingående balanser från {fy.label}.
              </li>
              <li>
                {longDate(plan.next_year_start)} återförs periodiseringarna och årets resultat förs till {target}.
              </li>
            </ol>
            <label className="flex items-start gap-2 rounded-md border border-gray-200 bg-gray-50 p-3">
              <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} className="mt-0.5 h-4 w-4" />
              <span>Jag har granskat bokslutet och vill slutföra det.</span>
            </label>
            <p className="flex items-start gap-2 text-gray-600">
              <CheckCircle2 className="mt-0.5 h-4 w-4 flex-shrink-0 text-gray-500" aria-hidden="true" />
              Hittar du ett fel efteråt kan en administratör öppna året igen, tills deklarationen eller årsredovisningen är
              markerad som inlämnad.
            </p>
          </div>
        </SimpleDialog>
      )}
    </div>
  )
}
