import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Info, Plus } from 'lucide-react'
import { accountApi, yearEndApi } from '@/services/api'
import { useCompany } from '@/contexts/CompanyContext'
import { useToast } from '@/contexts/ToastContext'
import type { Account, AdjustmentInput, AdjustmentKind, ClosingAdjustment, ClosingAdjustments, ClosingOverview } from '@/types'
import { getErrorMessage } from '@/utils/errors'
import { formatAmount, formatKr } from '@/utils/format'
import AdjustmentDialog from './AdjustmentDialog'
import StepFooter from './StepFooter'
import { longDate, nextDay } from './helpers'

interface Props {
  overview: ClosingOverview
  nextLabel: string
  onBack: () => void
  onNext: () => void
}

function signed(value: number): string {
  if (value === 0) return '0'
  return `${value > 0 ? '+' : '−'}${formatAmount(Math.abs(value))}`
}

export default function AdjustmentsStep({ overview, nextLabel, onBack, onNext }: Props) {
  const fy = overview.fiscal_year
  const { selectedCompany } = useCompany()
  const { showToast } = useToast()
  const [data, setData] = useState<ClosingAdjustments | null>(null)
  const [accounts, setAccounts] = useState<Account[]>([])
  const [editing, setEditing] = useState<{ kind: AdjustmentKind; adjustment: ClosingAdjustment | null } | null>(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    try {
      const r = await yearEndApi.adjustments(fy.id)
      setData(r.data)
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte läsa justeringarna'), 'error')
    }
  }, [fy.id, showToast])

  useEffect(() => {
    load()
    if (selectedCompany) accountApi.list(selectedCompany.id, fy.id).then((r) => setAccounts(r.data)).catch(() => {})
  }, [load, selectedCompany, fy.id])

  const save = async (input: AdjustmentInput) => {
    if (!editing) return
    setSaving(true)
    try {
      const r = editing.adjustment
        ? await yearEndApi.updateAdjustment(fy.id, editing.adjustment.id, input)
        : await yearEndApi.createAdjustment(fy.id, input)
      setData(r.data)
      setEditing(null)
      showToast('Justeringen är sparad', 'success')
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte spara justeringen'), 'error')
    } finally {
      setSaving(false)
    }
  }

  const remove = async (adj: ClosingAdjustment) => {
    if (!window.confirm(`Ta bort ”${adj.description}”?`)) return
    try {
      const r = await yearEndApi.deleteAdjustment(fy.id, adj.id)
      setData(r.data)
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte ta bort justeringen'), 'error')
    }
  }

  if (!data) return <p className="text-gray-500">Laddar…</p>

  const nextYearStart = longDate(nextDay(fy.end_date))
  const kindByKey = Object.fromEntries(data.kinds.map((k) => [k.key, k]))

  return (
    <div className="space-y-6">
      <section className="card space-y-3" aria-labelledby="depreciation-title">
        <h2 id="depreciation-title" className="text-lg font-semibold text-gray-900">
          Avskrivningar
        </h2>
        <p className="text-sm text-gray-700">
          Årets värdeminskning på inventarierna, hämtad från anläggningsregistret. Bokförs som en verifikation: debet
          avskrivningskontot (78xx), kredit ackumulerade avskrivningar (12x9).{' '}
          <Link to="/fixed-assets" className="font-medium text-primary-700 underline">
            Öppna anläggningsregistret
          </Link>
        </p>
        {data.depreciation.assets.length === 0 ? (
          <p className="text-sm text-gray-600">Inga avskrivningar att bokföra i år.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
                <tr>
                  <th scope="col" className="px-3 py-2">Tillgång</th>
                  <th scope="col" className="px-3 py-2">Anskaffad</th>
                  <th scope="col" className="px-3 py-2 text-right">Anskaffningsvärde</th>
                  <th scope="col" className="px-3 py-2 text-right">Avskrivning {fy.label}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200">
                {data.depreciation.assets.map((a) => (
                  <tr key={a.id}>
                    <th scope="row" className="px-3 py-2 text-left font-medium">{a.name}</th>
                    <td className="px-3 py-2">{a.acquisition_date}</td>
                    <td className="px-3 py-2 text-right font-mono">{formatAmount(a.acquisition_cost)}</td>
                    <td className="px-3 py-2 text-right font-mono">{formatAmount(a.depreciation)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="border-t-2 border-gray-300 font-semibold">
                <tr>
                  <th scope="row" className="px-3 py-2 text-left" colSpan={3}>
                    Summa avskrivningar
                  </th>
                  <td className="px-3 py-2 text-right font-mono">{formatAmount(data.depreciation.total)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </section>

      <section className="card space-y-3" aria-labelledby="accruals-title">
        <h2 id="accruals-title" className="text-lg font-semibold text-gray-900">
          Periodiseringar
        </h2>
        <p className="text-sm text-gray-700">
          Flyttar intäkter och kostnader till det år de hör till. De flesta återförs automatiskt {nextYearStart}, så att
          de inte räknas två gånger.
        </p>
        {data.adjustments.length > 0 && (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
                <tr>
                  <th scope="col" className="px-3 py-2">Typ</th>
                  <th scope="col" className="px-3 py-2">Beskrivning</th>
                  <th scope="col" className="px-3 py-2">Kontering</th>
                  <th scope="col" className="px-3 py-2 text-right">Påverkan på resultatet</th>
                  <th scope="col" className="px-3 py-2">Återförs</th>
                  <th scope="col" className="px-3 py-2">
                    <span className="sr-only">Åtgärd</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200">
                {data.adjustments.map((adj) => (
                  <tr key={adj.id}>
                    <td className="px-3 py-2">{adj.kind_label}</td>
                    <th scope="row" className="px-3 py-2 text-left font-normal">
                      {adj.description}
                      {adj.below_k2_threshold && (
                        <span className="block text-xs text-gray-500">
                          Under K2-gränsen på {formatKr(data.k2_threshold)}: behöver inte periodiseras.
                        </span>
                      )}
                    </th>
                    <td className="px-3 py-2 font-mono text-gray-700">
                      D {adj.debit_account} / K {adj.credit_account}
                    </td>
                    <td className="px-3 py-2 text-right font-mono">{signed(adj.result_effect)}</td>
                    <td className="px-3 py-2">{adj.reverse_next_year ? 'Ja' : 'Nej'}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right">
                      <button
                        type="button"
                        className="mr-3 font-medium text-primary-700 hover:underline"
                        onClick={() => setEditing({ kind: kindByKey[adj.kind], adjustment: adj })}
                      >
                        Ändra
                      </button>
                      <button type="button" className="font-medium text-red-700 hover:underline" onClick={() => remove(adj)}>
                        Ta bort
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="border-t-2 border-gray-300 font-semibold">
                <tr>
                  <th scope="row" colSpan={3} className="px-3 py-2 text-left">
                    Summa
                  </th>
                  <td className="px-3 py-2 text-right font-mono">{signed(data.result.adjustments)}</td>
                  <td colSpan={2} />
                </tr>
              </tfoot>
            </table>
          </div>
        )}
        <p className="flex items-start gap-2 rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
          <Info className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
          <span>
            <strong>K2-regeln:</strong> Belopp under {formatKr(data.k2_threshold)} per post behöver du inte periodisera.
          </span>
        </p>

        <h3 className="pt-2 font-semibold text-gray-900">Lägg till periodisering</h3>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.kinds.map((kind) => (
            <button
              key={kind.key}
              type="button"
              onClick={() => setEditing({ kind, adjustment: null })}
              className="flex flex-col items-start gap-1 rounded-lg border border-gray-200 bg-white p-4 text-left hover:border-primary-300 hover:bg-primary-50"
            >
              <span className="flex items-center gap-2 font-semibold text-gray-900">
                <Plus className="h-4 w-4 text-primary-700" aria-hidden="true" />
                {kind.label}
              </span>
              <span className="text-sm text-gray-600">{kind.description}</span>
              <span className="font-mono text-xs text-gray-500">{kind.posting}</span>
            </button>
          ))}
        </div>
      </section>

      <section className="card space-y-2" aria-labelledby="result-impact-title">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="result-impact-title" className="text-lg font-semibold text-gray-900">
            Påverkan på resultatet
          </h2>
          <Link to="/reports" className="text-sm font-medium text-primary-700 underline">
            Visa resultaträkningen
          </Link>
        </div>
        <dl className="divide-y divide-gray-100">
          {[
            ['Resultat före bokslut', data.result.before_closing],
            ['Avskrivningar', data.result.depreciation],
            ['Periodiseringar', data.result.adjustments],
          ].map(([label, value]) => (
            <div key={label as string} className="flex justify-between py-2 text-sm">
              <dt className="text-gray-700">{label}</dt>
              <dd className="font-mono">{formatKr(value as number)}</dd>
            </div>
          ))}
          <div className="flex justify-between py-2 font-semibold">
            <dt>Resultat efter justeringar</dt>
            <dd className="font-mono">{formatKr(data.result.after_adjustments)}</dd>
          </div>
        </dl>
      </section>

      <StepFooter onBack={onBack} onNext={onNext} nextLabel={`Nästa: ${nextLabel}`} />

      {editing && (
        <AdjustmentDialog
          kind={editing.kind}
          initial={editing.adjustment}
          accounts={accounts}
          accountNames={data.account_names}
          series={overview.series ?? 'B'}
          fiscalYearEndDate={fy.end_date}
          fiscalYearEnd={longDate(fy.end_date)}
          k2Threshold={Number(data.k2_threshold)}
          nextYearStart={nextYearStart}
          socialFeeRate={Number(data.vacation_social_fee_rate)}
          currentBalances={data.balances}
          saving={saving}
          onSubmit={save}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}
