import { useState } from 'react'
import SimpleDialog from '@/components/SimpleDialog'
import type { FixedAsset, FixedAssetDisposeInput } from '@/types'
import { formatKr, parseAmount } from '@/utils/format'

interface DisposeDialogProps {
  asset: FixedAsset
  saving: boolean
  onSubmit: (data: FixedAssetDisposeInput) => void
  onClose: () => void
}

export default function DisposeDialog({ asset, saving, onSubmit, onClose }: DisposeDialogProps) {
  const today = new Date().toISOString().slice(0, 10)
  const [kind, setKind] = useState<'sold' | 'scrapped'>('sold')
  const [date, setDate] = useState(today)
  const [saleText, setSaleText] = useState('')
  const [withVat, setWithVat] = useState(true)
  const [counter, setCounter] = useState(1930)
  const [error, setError] = useState<string | null>(null)

  const sale = kind === 'sold' ? parseAmount(saleText) : 0
  const vat = kind === 'sold' && withVat && sale ? Math.round(sale * 25) / 100 : 0

  const submit = () => {
    setError(null)
    if (!date) return setError('Ange datum.')
    if (kind === 'sold' && (sale === null || sale <= 0)) return setError('Ange priset exklusive moms.')
    onSubmit({ disposed_date: date, sale_amount: sale ?? 0, vat_amount: vat, counter_account: counter })
  }

  return (
    <SimpleDialog
      title={`Sälj eller utrangera ${asset.name}`}
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose} className="btn btn-secondary">
            Avbryt
          </button>
          <button type="button" onClick={submit} disabled={saving} className="btn btn-primary">
            {saving ? 'Bokför…' : kind === 'sold' ? 'Bokför försäljningen' : 'Bokför utrangeringen'}
          </button>
        </>
      }
    >
      <div className="space-y-4">
        <fieldset>
          <legend className="label">Vad har hänt?</legend>
          <div className="flex flex-col gap-2 sm:flex-row sm:gap-6">
            <label className="flex items-center gap-2 text-sm">
              <input type="radio" name="dispose-kind" checked={kind === 'sold'} onChange={() => setKind('sold')} />
              Såld
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="radio" name="dispose-kind" checked={kind === 'scrapped'} onChange={() => setKind('scrapped')} />
              Utrangerad (slängd, förstörd eller stulen)
            </label>
          </div>
        </fieldset>

        <div>
          <label className="label" htmlFor="dispose-date">Datum</label>
          <input id="dispose-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} className="input w-full" />
        </div>

        {kind === 'sold' && (
          <>
            <div>
              <label className="label" htmlFor="dispose-sale">Pris exklusive moms</label>
              <input id="dispose-sale" inputMode="decimal" value={saleText} onChange={(e) => setSaleText(e.target.value)} className="input w-full" placeholder="0,00" />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={withVat} onChange={(e) => setWithVat(e.target.checked)} />
              Försäljningen har moms 25 %{vat ? ` (${formatKr(vat)})` : ''}
            </label>
            <div>
              <label className="label" htmlFor="dispose-counter">Betalningen</label>
              <select id="dispose-counter" value={counter} onChange={(e) => setCounter(Number(e.target.value))} className="input w-full bg-white">
                <option value={1930}>Har kommit in på företagskontot (1930)</option>
                <option value={1510}>Är fakturerad men inte betald (1510)</option>
              </select>
            </div>
          </>
        )}

        <p className="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
          Reknir bokför avskrivningen fram till månaden före, tar bort tillgången från {asset.asset_account} och{' '}
          {asset.accumulated_account} och bokför skillnaden mot det bokförda värdet som vinst (3973) eller förlust
          (7973).
        </p>

        {error && (
          <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
            {error}
          </p>
        )}
      </div>
    </SimpleDialog>
  )
}
