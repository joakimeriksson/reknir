import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, CalendarCheck, CheckCircle2, Coins, Package, Plus, TrendingDown } from 'lucide-react'
import { fixedAssetApi } from '@/services/api'
import { useCompany } from '@/contexts/CompanyContext'
import { useFiscalYear } from '@/contexts/FiscalYearContext'
import { useToast } from '@/contexts/ToastContext'
import FiscalYearSelector from '@/components/FiscalYearSelector'
import StatCard from '@/components/StatCard'
import AssetForm from '@/components/fixed-assets/AssetForm'
import DisposeDialog from '@/components/fixed-assets/DisposeDialog'
import type { FixedAsset, FixedAssetDetail, FixedAssetInput, FixedAssetRegister, PurchaseCandidate } from '@/types'
import { getErrorMessage } from '@/utils/errors'
import { formatAmount, formatDateLong, formatKr } from '@/utils/format'

function lifeLabel(months: number): string {
  return months % 12 === 0 ? `${months / 12} år` : `${months} mån`
}

export default function FixedAssets() {
  const { selectedCompany } = useCompany()
  const { selectedFiscalYear } = useFiscalYear()
  const { showToast } = useToast()
  const [register, setRegister] = useState<FixedAssetRegister | null>(null)
  const [candidates, setCandidates] = useState<PurchaseCandidate[]>([])
  const [loading, setLoading] = useState(false)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [detail, setDetail] = useState<FixedAssetDetail | null>(null)
  const [form, setForm] = useState<'closed' | 'create' | 'edit'>('closed')
  const [disposing, setDisposing] = useState(false)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    if (!selectedCompany || !selectedFiscalYear) return
    setLoading(true)
    try {
      const [reg, cand] = await Promise.all([
        fixedAssetApi.register(selectedCompany.id, selectedFiscalYear.id),
        fixedAssetApi.purchaseCandidates(selectedCompany.id, selectedFiscalYear.id),
      ])
      setRegister(reg.data)
      setCandidates(cand.data)
      setSelectedId((prev) =>
        prev && reg.data.assets.some((a) => a.id === prev) ? prev : (reg.data.assets[0]?.id ?? null)
      )
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte läsa anläggningsregistret'), 'error')
    } finally {
      setLoading(false)
    }
  }, [selectedCompany, selectedFiscalYear, showToast])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    if (!selectedId) {
      setDetail(null)
      return
    }
    fixedAssetApi
      .get(selectedId)
      .then((r) => setDetail(r.data))
      .catch(() => setDetail(null))
  }, [selectedId, register])

  const save = async (data: FixedAssetInput) => {
    setSaving(true)
    try {
      if (form === 'edit' && detail) {
        const payload: Partial<FixedAssetInput> = detail.has_booked_depreciation
          ? { name: data.name, description: data.description }
          : data
        await fixedAssetApi.update(detail.id, payload)
        showToast('Tillgången är uppdaterad', 'success')
      } else {
        const created = await fixedAssetApi.create(data)
        setSelectedId(created.data.id)
        showToast(`${created.data.name} är tillagd i registret`, 'success')
      }
      setForm('closed')
      await load()
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte spara tillgången'), 'error')
    } finally {
      setSaving(false)
    }
  }

  const remove = async (asset: FixedAsset) => {
    if (!window.confirm(`Ta bort ${asset.name} ur registret? Inget är bokfört på tillgången än.`)) return
    try {
      await fixedAssetApi.delete(asset.id)
      showToast('Tillgången är borttagen', 'success')
      setSelectedId(null)
      await load()
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte ta bort tillgången'), 'error')
    }
  }

  const dispose = async (data: Parameters<typeof fixedAssetApi.dispose>[1]) => {
    if (!detail) return
    setSaving(true)
    try {
      await fixedAssetApi.dispose(detail.id, data)
      showToast('Avyttringen är bokförd', 'success')
      setDisposing(false)
      await load()
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte bokföra avyttringen'), 'error')
    } finally {
      setSaving(false)
    }
  }

  if (!selectedCompany) {
    return <p className="text-gray-600">Välj ett företag.</p>
  }

  const fyLabel = register?.fiscal_year_label ?? selectedFiscalYear?.label ?? ''
  const fyEnd = formatDateLong(register?.fiscal_year_end)
  const assets = register?.assets ?? []
  const activeCount = assets.filter((a) => !a.year?.disposed_in_year).length

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <h1 className="text-3xl font-bold">Anläggningar</h1>
          <p className="mt-1 text-gray-600">
            Inventarier och andra tillgångar som skrivs av över flera år. Avskrivningarna bokförs i bokslutet.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <FiscalYearSelector />
          <button type="button" onClick={() => setForm('create')} className="btn btn-primary flex items-center gap-2">
            <Plus className="h-4 w-4" />
            Lägg till tillgång
          </button>
        </div>
      </div>

      {register && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard
            title="Anskaffningsvärde"
            value={formatKr(register.totals.acquisition_cost)}
            subtitle={`${activeCount} ${activeCount === 1 ? 'tillgång' : 'tillgångar'}`}
            icon={Package}
            color="blue"
          />
          <StatCard
            title="Ack. avskrivningar"
            value={formatKr(register.totals.accumulated_end)}
            subtitle={`per ${fyEnd}`}
            icon={TrendingDown}
            color="purple"
          />
          <StatCard
            title="Bokfört värde"
            value={formatKr(register.totals.book_value_end)}
            subtitle={`per ${fyEnd}`}
            icon={Coins}
            color="green"
          />
          <StatCard
            title={`Avskrivning ${fyLabel}`}
            value={formatKr(register.totals.depreciation)}
            subtitle={register.depreciation_booked ? 'Bokförd' : 'Bokförs i bokslutet'}
            icon={CalendarCheck}
            color="yellow"
          />
        </div>
      )}

      <section className="card p-0">
        <h2 className="px-6 pt-6 text-lg font-semibold text-gray-900">Tillgångar</h2>
        {loading && !register ? (
          <p className="px-6 py-6 text-gray-500">Laddar…</p>
        ) : assets.length === 0 ? (
          <div className="px-6 py-6 text-gray-600">
            <p>Inga tillgångar i registret för {fyLabel}.</p>
            <p className="mt-1 text-sm">
              Lägg till inventarier, datorer eller bilar som kostar mer än ett halvt prisbasbelopp. Billigare saker
              bokförs direkt som kostnad.
            </p>
          </div>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
                <tr>
                  <th scope="col" className="px-6 py-3">Tillgång</th>
                  <th scope="col" className="px-3 py-3">Konto</th>
                  <th scope="col" className="px-3 py-3">Anskaffad</th>
                  <th scope="col" className="px-3 py-3 text-right">Anskaffnings&shy;värde</th>
                  <th scope="col" className="px-3 py-3 text-right">Nyttjande&shy;tid</th>
                  <th scope="col" className="px-3 py-3 text-right">Avskrivning {fyLabel}</th>
                  <th scope="col" className="px-3 py-3 text-right">Ack. avskr. {fyEnd}</th>
                  <th scope="col" className="px-6 py-3 text-right">Bokfört värde</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200">
                {assets.map((asset) => (
                  <tr key={asset.id} className={asset.id === selectedId ? 'bg-primary-50' : undefined}>
                    <th scope="row" className="px-6 py-3 text-left font-normal">
                      <button
                        type="button"
                        onClick={() => setSelectedId(asset.id)}
                        className="font-medium text-primary-700 hover:text-primary-800 hover:underline"
                      >
                        {asset.name}
                      </button>
                      <div className="text-xs text-gray-500">
                        {asset.year?.disposed_in_year
                          ? `${asset.disposal_amount ? 'Såld' : 'Utrangerad'} ${asset.disposed_date}`
                          : asset.purchase_verification_label
                            ? `Inköp ${asset.purchase_verification_label}`
                            : asset.category_label}
                      </div>
                    </th>
                    <td className="px-3 py-3 font-mono text-gray-700">{asset.asset_account}</td>
                    <td className="px-3 py-3 text-gray-700">{asset.acquisition_date}</td>
                    <td className="px-3 py-3 text-right font-mono">{formatAmount(asset.acquisition_cost)}</td>
                    <td className="px-3 py-3 text-right">{lifeLabel(asset.useful_life_months)}</td>
                    <td className="px-3 py-3 text-right font-mono">{formatAmount(asset.year?.depreciation)}</td>
                    <td className="px-3 py-3 text-right font-mono">
                      {asset.year?.disposed_in_year ? '–' : formatAmount(asset.year?.accumulated_end)}
                    </td>
                    <td className="px-6 py-3 text-right font-mono">{formatAmount(asset.year?.book_value_end)}</td>
                  </tr>
                ))}
              </tbody>
              {register && (
                <tfoot className="border-t-2 border-gray-300 font-semibold">
                  <tr>
                    <th scope="row" className="px-6 py-3 text-left">Summa</th>
                    <td />
                    <td />
                    <td className="px-3 py-3 text-right font-mono">{formatAmount(register.totals.acquisition_cost)}</td>
                    <td />
                    <td className="px-3 py-3 text-right font-mono">{formatAmount(register.totals.depreciation)}</td>
                    <td className="px-3 py-3 text-right font-mono">{formatAmount(register.totals.accumulated_end)}</td>
                    <td className="px-6 py-3 text-right font-mono">{formatAmount(register.totals.book_value_end)}</td>
                  </tr>
                </tfoot>
              )}
            </table>
          </div>
        )}
        {register && register.reconciliation.length > 0 && <ReconciliationNote register={register} />}
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {detail && (
          <PlanCard
            asset={detail}
            onEdit={() => setForm('edit')}
            onDispose={() => setDisposing(true)}
            onDelete={() => remove(detail)}
          />
        )}
        {form !== 'closed' && register && (
          <AssetForm
            key={form === 'edit' ? `edit-${detail?.id}` : 'create'}
            companyId={selectedCompany.id}
            categories={register.categories}
            candidates={candidates}
            halfPriceBaseAmount={register.half_price_base_amount}
            fiscalYearLabel={fyLabel}
            initial={form === 'edit' ? detail : null}
            saving={saving}
            onSubmit={save}
            onCancel={() => setForm('closed')}
          />
        )}
      </div>

      {disposing && detail && (
        <DisposeDialog asset={detail} saving={saving} onSubmit={dispose} onClose={() => setDisposing(false)} />
      )}
    </div>
  )
}

function ReconciliationNote({ register }: { register: FixedAssetRegister }) {
  if (register.reconciled) {
    const parts = register.reconciliation.map((r) => `${r.account_number} ${r.name}: ${formatKr(r.ledger)}`)
    return (
      <div className="m-6 mt-4 flex items-start gap-3 rounded-md border border-green-200 bg-green-50 p-4 text-sm text-green-900">
        <CheckCircle2 className="mt-0.5 h-5 w-5 flex-shrink-0 text-green-600" aria-hidden="true" />
        <p>
          <strong>Registret stämmer med bokföringen.</strong> {parts.join('. ')}.
          {!register.depreciation_booked &&
            ` Årets ${formatKr(register.totals.depreciation)} bokförs när du gör bokslutet.`}
        </p>
      </div>
    )
  }
  return (
    <div className="m-6 mt-4 flex items-start gap-3 rounded-md border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
      <AlertTriangle className="mt-0.5 h-5 w-5 flex-shrink-0 text-amber-600" aria-hidden="true" />
      <div>
        <p>
          <strong>Registret och bokföringen skiljer sig åt.</strong> Antingen saknas en tillgång i registret, eller så
          har kontona bokförts för hand.
        </p>
        <ul className="mt-2 space-y-1">
          {register.reconciliation
            .filter((r) => r.difference !== 0)
            .map((r) => (
              <li key={r.account_number}>
                {r.account_number} {r.name}: bokföringen {formatKr(r.ledger)}, registret {formatKr(r.register)} (skillnad{' '}
                {formatKr(r.difference)}).{' '}
                <Link to="/accounts" className="underline">
                  Visa kontoplanen
                </Link>
              </li>
            ))}
        </ul>
      </div>
    </div>
  )
}

const STATUS_LABEL: Record<string, string> = { booked: 'Bokförd', plan: 'Plan' }

function PlanCard({
  asset,
  onEdit,
  onDispose,
  onDelete,
}: {
  asset: FixedAssetDetail
  onEdit: () => void
  onDispose: () => void
  onDelete: () => void
}) {
  const months = new Date(`${asset.acquisition_date}T00:00:00`).toLocaleDateString('sv-SE', {
    month: 'long',
    year: 'numeric',
  })
  return (
    <section className="card space-y-4" aria-labelledby="plan-title">
      <div>
        <h2 id="plan-title" className="text-lg font-semibold text-gray-900">
          {asset.name} – avskrivningsplan
        </h2>
        <p className="mt-1 text-sm text-gray-600">
          Linjärt över {asset.useful_life_months} månader från {months}. Restvärde {formatKr(asset.residual_value)}.
          Konton {asset.asset_account}, {asset.accumulated_account} och {asset.expense_account}.
          {asset.opening_accumulated_depreciation > 0 &&
            ` Avskrivet i tidigare program: ${formatKr(asset.opening_accumulated_depreciation)} per ${asset.opening_accumulated_as_of}.`}
        </p>
      </div>
      <div className="overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
            <tr>
              <th scope="col" className="px-3 py-2">År</th>
              <th scope="col" className="px-3 py-2 text-right">Avskriv&shy;ning</th>
              <th scope="col" className="px-3 py-2 text-right">Ack. avskr.</th>
              <th scope="col" className="px-3 py-2 text-right">Bokfört värde</th>
              <th scope="col" className="px-3 py-2">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {asset.plan.map((row) => (
              <tr key={row.start_date}>
                <th scope="row" className="px-3 py-2 text-left font-medium">{row.label}</th>
                <td className="px-3 py-2 text-right font-mono">{formatAmount(row.depreciation)}</td>
                <td className="px-3 py-2 text-right font-mono">{formatAmount(row.accumulated)}</td>
                <td className="px-3 py-2 text-right font-mono">{formatAmount(row.book_value)}</td>
                <td className="px-3 py-2">
                  {row.status === 'pending' ? (
                    <span className="rounded-full bg-sky-100 px-2 py-0.5 text-xs font-semibold text-sky-800">
                      I bokslut {row.label}
                    </span>
                  ) : row.status === 'booked' ? (
                    <span className="rounded-full bg-green-100 px-2 py-0.5 text-xs font-semibold text-green-800">
                      {STATUS_LABEL.booked}
                    </span>
                  ) : (
                    <span className="text-gray-500">{STATUS_LABEL.plan}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {asset.disposed_date ? (
        <p className="text-sm text-gray-600">
          {asset.disposal_amount ? 'Såld' : 'Utrangerad'} {asset.disposed_date}
          {asset.disposal_amount ? ` för ${formatKr(asset.disposal_amount)} exkl. moms` : ''}.
        </p>
      ) : (
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={onEdit} className="btn btn-secondary">
            Redigera
          </button>
          <button type="button" onClick={onDispose} className="btn btn-secondary">
            Sälj eller utrangera…
          </button>
          {!asset.has_booked_depreciation && (
            <button type="button" onClick={onDelete} className="btn btn-outline-danger">
              Ta bort
            </button>
          )}
        </div>
      )}
    </section>
  )
}
