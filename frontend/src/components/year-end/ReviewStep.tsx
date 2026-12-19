import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, Info } from 'lucide-react'
import { yearEndApi } from '@/services/api'
import { useToast } from '@/contexts/ToastContext'
import type { ClosingOverview, ClosingPlan } from '@/types'
import { getErrorMessage } from '@/utils/errors'
import { formatKr } from '@/utils/format'
import PlanTable from './PlanTable'
import StepFooter from './StepFooter'
import { longDate } from './helpers'

interface Props {
  overview: ClosingOverview
  onBack: () => void
  onNext: () => void
}

export default function ReviewStep({ overview, onBack, onNext }: Props) {
  const fy = overview.fiscal_year
  const { showToast } = useToast()
  const [plan, setPlan] = useState<ClosingPlan | null>(null)

  useEffect(() => {
    yearEndApi
      .plan(fy.id)
      .then((r) => setPlan(r.data))
      .catch((err) => showToast(getErrorMessage(err, 'Kunde inte räkna fram bokslutet'), 'error'))
  }, [fy.id, showToast])

  if (!plan) return <p className="text-gray-500">Räknar fram bokslutet…</p>
  const nextLabel = plan.next_year_label ?? 'nästa år'
  const hasVacationPay = plan.closing_entries.some((e) => e.lines.some((l) => l.account_number === 2920))

  return (
    <div className="space-y-6">
      <section className="card space-y-3" aria-labelledby="review-entries-title">
        <h2 id="review-entries-title" className="text-lg font-semibold text-gray-900">
          Bokslutsverifikationer {longDate(fy.end_date)}
        </h2>
        <p className="text-sm text-gray-700">
          Så här kommer bokslutet att bokföras. Inget är bokfört ännu: det sker när du slutför. Bokslutet får en egen
          serie, {plan.series}, så att det syns tydligt i verifikationslistan.
        </p>
        {plan.closing_entries.length === 0 ? (
          <p className="text-sm text-gray-600">Inga bokslutsposter.</p>
        ) : (
          <PlanTable entries={plan.closing_entries} caption="Bokslutsverifikationer" />
        )}
        {plan.notes.map((note) => (
          <p key={note} className="text-sm text-amber-800">
            {note}
          </p>
        ))}
      </section>

      <section className="card space-y-3" aria-labelledby="review-next-title">
        <h2 id="review-next-title" className="text-lg font-semibold text-gray-900">
          Det här händer {longDate(plan.next_year_start)}
        </h2>
        <p className="text-sm text-gray-700">
          Reknir skapar det nya året om det saknas och bokför det som hör till årsskiftet automatiskt.
        </p>
        {plan.next_year_entries.length > 0 && <PlanTable entries={plan.next_year_entries} caption="Verifikationer på årets första dag" />}
        <ul className="list-disc space-y-1 pl-5 text-sm text-gray-700">
          <li>
            Ingående balanser för {nextLabel} sätts till de utgående balanserna för {fy.label} på alla tillgångs-,
            skuld- och eget kapital-konton.
          </li>
          {hasVacationPay && <li>Semesterlöneskulden ligger kvar och justeras i nästa bokslut.</li>}
        </ul>
      </section>

      <section className="card space-y-3" aria-labelledby="review-reports-title">
        <h2 id="review-reports-title" className="text-lg font-semibold text-gray-900">
          Rapporter efter bokslutet
        </h2>
        <ul className="space-y-1 text-sm text-gray-700">
          <li className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-green-600" aria-hidden="true" />
            Resultaträkningen visar årets resultat {formatKr(plan.final_result)}.
          </li>
          {plan.result_accounts_closed && (
            <li className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 text-green-600" aria-hidden="true" />
              Balansräkningen balanserar.
            </li>
          )}
        </ul>
        <p className="flex items-start gap-2 text-sm text-gray-600">
          <Info className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
          Rapporterna under{' '}
          <Link to="/reports" className="font-medium text-primary-700 underline">
            Rapporter
          </Link>{' '}
          visar bokslutets poster när bokslutet är slutfört.
        </p>
      </section>

      {overview.acknowledgements.length > 0 && (
        <section className="card space-y-3" aria-labelledby="review-acks-title">
          <h2 id="review-acks-title" className="text-lg font-semibold text-gray-900">
            Kvitterade varningar
          </h2>
          <ul className="space-y-3">
            {overview.acknowledgements.map((a) => (
              <li key={a.code} className="text-sm text-gray-700">
                ”{a.note}”
                {a.user && (
                  <span className="text-gray-500">
                    {' '}
                    – {a.user}, {longDate(a.at.slice(0, 10))}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      <StepFooter onBack={onBack} onNext={onNext} nextLabel="Nästa: Slutför" />
    </div>
  )
}
