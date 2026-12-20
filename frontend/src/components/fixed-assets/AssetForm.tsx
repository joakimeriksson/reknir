import { useState } from 'react'
import type { AssetCategory, FixedAsset, FixedAssetInput, PurchaseCandidate } from '@/types'
import { formatAmount, formatKr, parseAmount } from '@/utils/format'

interface AssetFormProps {
  companyId: number
  categories: AssetCategory[]
  candidates: PurchaseCandidate[]
  halfPriceBaseAmount: number
  fiscalYearLabel: string
  initial: FixedAsset | null
  saving: boolean
  onSubmit: (data: FixedAssetInput) => void
  onCancel: () => void
}

const LIFE_CHOICES = [
  { months: 36, label: '3 år' },
  { months: 60, label: '5 år (vanligast)' },
  { months: 120, label: '10 år' },
]

function amountText(value: number | null | undefined): string {
  return value ? String(value).replace('.', ',') : ''
}

export default function AssetForm({
  companyId,
  categories,
  candidates,
  halfPriceBaseAmount,
  fiscalYearLabel,
  initial,
  saving,
  onSubmit,
  onCancel,
}: AssetFormProps) {
  const locked = !!initial?.has_booked_depreciation
  const initialLife = initial?.useful_life_months ?? 60
  const [name, setName] = useState(initial?.name ?? '')
  const [description, setDescription] = useState(initial?.description ?? '')
  const [category, setCategory] = useState(initial?.category ?? categories[0]?.key ?? 'inventarier')
  const [acquisitionDate, setAcquisitionDate] = useState(initial?.acquisition_date ?? '')
  const [costText, setCostText] = useState(amountText(initial?.acquisition_cost))
  const [lifeChoice, setLifeChoice] = useState<string>(
    LIFE_CHOICES.some((c) => c.months === initialLife) ? String(initialLife) : 'other'
  )
  const [lifeMonthsText, setLifeMonthsText] = useState(String(initialLife))
  const [residualText, setResidualText] = useState(amountText(initial?.residual_value) || '0')
  const [purchaseId, setPurchaseId] = useState<number | null>(initial?.purchase_verification_id ?? null)
  const [takenOver, setTakenOver] = useState(!!initial?.opening_accumulated_depreciation)
  const [openingText, setOpeningText] = useState(amountText(initial?.opening_accumulated_depreciation))
  const [openingAsOf, setOpeningAsOf] = useState(initial?.opening_accumulated_as_of ?? '')
  const [error, setError] = useState<string | null>(null)
  // An asset stays on the account its purchase is booked on, also when that isn't the category's own (1221)
  const [bookedOn, setBookedOn] = useState<{ asset: number; accumulated: number } | null>(() => {
    if (!initial) return null
    const own = categories.find((c) => c.key === initial.category)
    const differs = own?.asset_account !== initial.asset_account || own?.accumulated_account !== initial.accumulated_account
    return differs || initial.purchase_verification_id
      ? { asset: initial.asset_account, accumulated: initial.accumulated_account }
      : null
  })

  const selectedCategory = categories.find((c) => c.key === category)
  const cost = parseAmount(costText)
  const lifeMonths = lifeChoice === 'other' ? Number(lifeMonthsText) : Number(lifeChoice)

  const pickCandidate = (id: number | null) => {
    setPurchaseId(id)
    if (locked) return
    const candidate = candidates.find((c) => c.verification_id === id)
    if (candidate) setBookedOn({ asset: candidate.account_number, accumulated: candidate.accumulated_account })
    else if (initial && id && id === initial.purchase_verification_id)
      setBookedOn({ asset: initial.asset_account, accumulated: initial.accumulated_account })
    else setBookedOn(null)
    if (!candidate) return
    if (!acquisitionDate) setAcquisitionDate(candidate.transaction_date)
    if (!costText) setCostText(amountText(candidate.amount))
    if (!name) setName(candidate.description)
    setCategory(candidate.category)
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    const residual = parseAmount(residualText || '0')
    const opening = takenOver ? parseAmount(openingText) : 0
    if (!name.trim()) return setError('Ange en benämning.')
    if (!acquisitionDate) return setError('Ange anskaffningsdatum.')
    if (cost === null || cost <= 0) return setError('Ange anskaffningsvärdet exklusive moms.')
    if (!Number.isInteger(lifeMonths) || lifeMonths < 1 || lifeMonths > 600)
      return setError('Nyttjandetiden ska vara mellan 1 och 600 månader.')
    if (residual === null || residual < 0) return setError('Restvärdet ska vara ett belopp (0 om inget).')
    if (takenOver && (opening === null || opening <= 0 || !openingAsOf))
      return setError('Ange hur mycket som redan är avskrivet och per vilket datum.')
    onSubmit({
      company_id: companyId,
      name: name.trim(),
      description: description.trim() || null,
      category,
      ...(bookedOn && { asset_account: bookedOn.asset, accumulated_account: bookedOn.accumulated }),
      acquisition_date: acquisitionDate,
      acquisition_cost: cost,
      residual_value: residual,
      useful_life_months: lifeMonths,
      opening_accumulated_depreciation: takenOver ? (opening ?? 0) : 0,
      opening_accumulated_as_of: takenOver ? openingAsOf : null,
      purchase_verification_id: purchaseId,
    })
  }

  const inputClass = 'w-full px-3 py-2 border border-gray-300 rounded-md disabled:bg-gray-100 disabled:text-gray-500'

  return (
    <form onSubmit={submit} className="card space-y-4" aria-labelledby="asset-form-title">
      <h2 id="asset-form-title" className="text-lg font-semibold text-gray-900">
        {initial ? `Redigera ${initial.name}` : 'Lägg till tillgång'}
      </h2>

      {locked && (
        <p className="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
          Avskrivningar är redan bokförda, så bara benämning och beskrivning kan ändras. Är något annat fel: sälj eller
          utrangera tillgången och lägg upp den på nytt.
        </p>
      )}

      <div>
        <label className="label" htmlFor="asset-name">Benämning</label>
        <input id="asset-name" className={inputClass} value={name} onChange={(e) => setName(e.target.value)} placeholder="T.ex. Kaffemaskin" />
      </div>

      <div>
        <label className="label" htmlFor="asset-category">Typ av tillgång</label>
        <select id="asset-category" className={inputClass} value={category} disabled={locked} onChange={(e) => setCategory(e.target.value)}>
          {categories.map((c) => (
            <option key={c.key} value={c.key}>
              {c.label} ({c.asset_account}, {c.accumulated_account}, {c.expense_account})
            </option>
          ))}
        </select>
        {bookedOn && selectedCategory && bookedOn.asset !== selectedCategory.asset_account && (
          <p className="mt-1 text-xs text-gray-500">
            Tillgången ligger kvar på {bookedOn.asset}, där inköpet är bokfört. Avskrivningen bokförs på{' '}
            {selectedCategory.expense_account} och {bookedOn.accumulated}.
          </p>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <label className="label" htmlFor="asset-date">Anskaffningsdatum</label>
          <input id="asset-date" type="date" className={inputClass} value={acquisitionDate} disabled={locked} onChange={(e) => setAcquisitionDate(e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="asset-cost">Anskaffningsvärde exkl. moms</label>
          <input id="asset-cost" inputMode="decimal" className={inputClass} value={costText} disabled={locked} onChange={(e) => setCostText(e.target.value)} placeholder="0,00" />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <label className="label" htmlFor="asset-life">Nyttjandetid</label>
          <select id="asset-life" className={inputClass} value={lifeChoice} disabled={locked} onChange={(e) => setLifeChoice(e.target.value)}>
            {LIFE_CHOICES.map((c) => (
              <option key={c.months} value={c.months}>{c.label}</option>
            ))}
            <option value="other">Annan, i månader</option>
          </select>
          {lifeChoice === 'other' && (
            <input
              aria-label="Nyttjandetid i månader"
              inputMode="numeric"
              className={`${inputClass} mt-2`}
              value={lifeMonthsText}
              disabled={locked}
              onChange={(e) => setLifeMonthsText(e.target.value.replace(/\D/g, ''))}
            />
          )}
          {!locked && lifeMonths > 0 && lifeMonths < 60 && (
            <p className="mt-1 text-xs text-gray-500">
              Kortare tid än fem år kan ge en större avskrivning än skattereglerna tillåter. Då får du inte dra av hela
              beloppet i deklarationen.
            </p>
          )}
        </div>
        <div>
          <label className="label" htmlFor="asset-residual">Restvärde</label>
          <input id="asset-residual" inputMode="decimal" className={inputClass} value={residualText} disabled={locked} onChange={(e) => setResidualText(e.target.value)} />
          <p className="mt-1 text-xs text-gray-500">Det tillgången väntas vara värd när den är förbrukad. Oftast 0.</p>
        </div>
      </div>

      <div>
        <label className="label" htmlFor="asset-purchase">Inköpsverifikation (valfritt)</label>
        <select
          id="asset-purchase"
          className={inputClass}
          value={purchaseId ?? ''}
          disabled={locked}
          onChange={(e) => pickCandidate(e.target.value ? Number(e.target.value) : null)}
        >
          <option value="">Välj verifikation…</option>
          {initial?.purchase_verification_id && !candidates.some((c) => c.verification_id === initial.purchase_verification_id) && (
            <option value={initial.purchase_verification_id}>{initial.purchase_verification_label}</option>
          )}
          {candidates.map((c) => (
            <option key={c.verification_id} value={c.verification_id}>
              {c.label} {c.transaction_date} – {c.description} ({formatKr(c.amount)} på {c.account_number})
            </option>
          ))}
        </select>
        <p className="mt-1 text-xs text-gray-500">
          Verifikationer i {fiscalYearLabel} som bokför något på ett konto för inventarier (12xx).
        </p>
      </div>

      <div>
        <label className="flex items-center gap-2 text-sm font-medium text-gray-700">
          <input type="checkbox" checked={takenOver} disabled={locked} onChange={(e) => setTakenOver(e.target.checked)} className="h-4 w-4" />
          Tillgången är redan delvis avskriven i ett tidigare program
        </label>
        {takenOver && (
          <div className="mt-2 grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="asset-opening">Avskrivet hittills</label>
              <input id="asset-opening" inputMode="decimal" className={inputClass} value={openingText} disabled={locked} onChange={(e) => setOpeningText(e.target.value)} />
            </div>
            <div>
              <label className="label" htmlFor="asset-opening-date">Per datum</label>
              <input id="asset-opening-date" type="date" className={inputClass} value={openingAsOf} disabled={locked} onChange={(e) => setOpeningAsOf(e.target.value)} />
              <p className="mt-1 text-xs text-gray-500">Oftast sista dagen i det senaste bokslutet.</p>
            </div>
          </div>
        )}
      </div>

      <div>
        <label className="label" htmlFor="asset-description">Beskrivning (valfritt)</label>
        <textarea id="asset-description" rows={2} className={inputClass} value={description} onChange={(e) => setDescription(e.target.value)} />
      </div>

      {!initial && (
        <p className="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
          <strong>Tips:</strong> Kostar tillgången mindre än ett halvt prisbasbelopp ({formatAmount(halfPriceBaseAmount)} kr
          för {fiscalYearLabel}) får du bokföra den direkt som kostnad i stället.
          {cost !== null && cost > 0 && cost < halfPriceBaseAmount && ' Den här tillgången är under gränsen.'}
        </p>
      )}

      {error && (
        <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          {error}
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={saving} className="btn btn-primary">
          {saving ? 'Sparar…' : initial ? 'Spara ändringar' : 'Spara tillgång'}
        </button>
        <button type="button" onClick={onCancel} className="btn btn-secondary">
          Avbryt
        </button>
      </div>
    </form>
  )
}
