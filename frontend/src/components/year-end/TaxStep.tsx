import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, Info } from 'lucide-react'
import { yearEndApi } from '@/services/api'
import { useToast } from '@/contexts/ToastContext'
import type { ClosingFund, ClosingOverview, ClosingTax, ClosingUpdateInput } from '@/types'
import { getErrorMessage } from '@/utils/errors'
import { formatAmount, formatKr, parseAmount } from '@/utils/format'
import Chip from './Chip'
import FundChoice from './FundChoice'
import NeDeclarationSection from './NeDeclarationSection'
import StepFooter from './StepFooter'
import TaxAdjustmentFields from './TaxAdjustmentFields'
import { longDate, nextDay } from './helpers'

interface Props {
  overview: ClosingOverview
  onBack: () => void
  onNext: () => void
}

function percent(value: number | undefined): string {
  return `${((value ?? 0) * 100).toLocaleString('sv-SE', { maximumFractionDigits: 2 })} %`
}

/** An amount the user may override; empty means "use what Reknir computed". */
function OverrideInput({
  id,
  label,
  value,
  overridden,
  onSave,
}: {
  id: string
  label: string
  value: number
  overridden: boolean
  onSave: (value: number | null) => void
}) {
  const [text, setText] = useState(overridden ? String(value).replace('.', ',') : '')
  useEffect(() => setText(overridden ? String(value).replace('.', ',') : ''), [value, overridden])
  const save = () => {
    const parsed = text.trim() === '' ? null : parseAmount(text)
    if (text.trim() !== '' && parsed === null) return
    onSave(parsed)
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <input
        id={id}
        inputMode="decimal"
        value={text}
        placeholder="Ange själv"
        onChange={(e) => setText(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => e.key === 'Enter' && save()}
        className="input w-32 py-1 text-right font-mono text-sm"
      />
      {overridden && (
        <button type="button" onClick={() => onSave(null)} className="text-xs font-medium text-primary-700 underline">
          Använd Reknirs värde
        </button>
      )}
    </span>
  )
}

export default function TaxStep({ overview, onBack, onNext }: Props) {
  const fy = overview.fiscal_year
  const ef = overview.profile?.form === 'sole_trader'
  const { showToast } = useToast()
  const [data, setData] = useState<ClosingTax | null>(null)

  const load = useCallback(async () => {
    try {
      const r = await yearEndApi.tax(fy.id)
      setData(r.data)
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte räkna fram skatten'), 'error')
    }
  }, [fy.id, showToast])

  useEffect(() => {
    load()
  }, [load])

  const update = async (input: ClosingUpdateInput) => {
    try {
      await yearEndApi.update(fy.id, input)
      await load()
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte spara'), 'error')
    }
  }

  if (!data) return <p className="text-gray-500">Räknar…</p>
  const t = data.tax
  const nextStart = longDate(nextDay(fy.end_date))
  const reserves = data.control_balance?.from_untaxed_reserves ?? 0
  const reservesText = reserves ? ` (varav ${formatKr(reserves)} från obeskattade reserver)` : ''

  if (ef && t.ne) {
    return (
      <div className="space-y-6">
        <p className="flex items-start gap-2 rounded-md border border-blue-200 bg-blue-50 p-4 text-sm text-blue-800">
          <Info className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
          <span>
            <strong>Enskild firma:</strong> Firman betalar ingen egen skatt, så ingen skatt bokförs. Resultatet beskattas
            hos dig som person via NE-bilagan i din inkomstdeklaration. I bokföringen förs resultatet till eget kapital.
          </span>
        </p>

        {data.equity && (
          <section className="card space-y-3" aria-labelledby="equity-title">
            <h2 id="equity-title" className="text-lg font-semibold text-gray-900">
              Eget kapital
            </h2>
            <p className="text-sm text-gray-700">
              Årets resultat bokförs på 2019. Det du tagit ut och satt in under året syns här.
            </p>
            <table className="min-w-full text-sm">
              <tbody className="divide-y divide-gray-200">
                {data.equity.rows.map((row) => (
                  <tr key={row.account_number}>
                    <th scope="row" className="py-2 text-left font-normal">
                      {row.account_number} {row.account_number === 2010 ? 'Eget kapital vid årets början' : row.name}
                    </th>
                    <td className="py-2 text-right font-mono">{formatAmount(row.amount)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="border-t-2 border-gray-300 font-semibold">
                <tr>
                  <th scope="row" className="py-2 text-left">
                    Eget kapital {longDate(fy.end_date)}
                  </th>
                  <td className="py-2 text-right font-mono">{formatAmount(data.equity.total)}</td>
                </tr>
              </tfoot>
            </table>
            <p className="text-sm text-gray-600">
              {nextStart} förs uttag, insättningar och årets resultat (2011–2019) över till 2010 Eget kapital, så att det
              nya året börjar från noll på de kontona.
            </p>
          </section>
        )}

        <NeDeclarationSection overview={overview} tax={t} onUpdate={update} />

        <StepFooter onBack={onBack} onNext={onNext} nextLabel="Nästa: Granska" />
      </div>
    )
  }

  // aktiebolag
  // The funds come oldest first, and an older one is always returned before a newer one:
  // choosing a fund takes the older ones with it, and leaving one out leaves the newer ones too.
  const voluntaryFunds = data.funds.filter((f) => f.reversible && !f.mandatory)
  const reversalsAfter = (fund: ClosingFund, chosen: boolean) =>
    voluntaryFunds.slice(0, voluntaryFunds.indexOf(fund) + (chosen ? 1 : 0)).map((f) => f.account_number)
  const rows: [string, string, number, JSX.Element | null][] = [
    ['Resultat efter justeringar', 'Från steg 2', t.result_after_adjustments ?? 0, null],
  ]
  const pension = t.pension_tax
  if (pension)
    rows.push([
      '− Särskild löneskatt på pensionskostnader',
      `${percent(pension.rate)} av tjänstepensionen på 7410–7419, ${formatKr(pension.base)}. Bokförs på 7533 mot 2514.${
        pension.booked_before ? ` ${formatKr(pension.booked_before)} är redan bokfört.` : ''
      } Stämmer inte underlaget? Ange det själv.`,
      -pension.to_book,
      <OverrideInput
        key="pension"
        id="override-pension"
        label="Underlag för särskild löneskatt"
        value={pension.base}
        overridden={pension.base_overridden}
        onSave={(v) => update({ pension_base_override: v })}
      />,
    ])
  if (t.fund_reversals) rows.push(['+ Återföring av periodiseringsfonder', 'Bokförs på 8819', t.fund_reversals, null])
  if (t.other_dispositions) rows.push(['+ Övriga bokslutsdispositioner', 'Redan bokförda', t.other_dispositions, null])
  rows.push([
    '+ Kostnader som inte är avdragsgilla',
    '',
    t.non_deductible,
    <TaxAdjustmentFields key="nd" kind="non_deductible" tax={t} onUpdate={update} />,
  ])
  rows.push([
    '+ Schablonintäkt på periodiseringsfonder',
    `${percent(t.schablon_rate)} av ${formatKr(t.funds_at_start)} i fonder vid årets början${
      t.schablon_months && Number(t.schablon_months) !== 12
        ? `, justerat för ett räkenskapsår på ${Number(t.schablon_months).toLocaleString('sv-SE', { maximumFractionDigits: 1 })} månader`
        : ''
    }`,
    t.schablon ?? 0,
    null,
  ])
  if (t.uplift) rows.push(['+ Uppräknat belopp vid återföring', 'Fonder från räkenskapsår som började före 2021 beskattas högre än de är bokförda', t.uplift, null])
  rows.push([
    '− Intäkter som inte är skattepliktiga',
    '',
    -t.tax_free,
    <TaxAdjustmentFields key="tf" kind="tax_free" tax={t} onUpdate={update} />,
  ])
  rows.push([
    '− Underskott från tidigare år',
    t.previous_loss_auto ? 'Enligt förra årets bokslut' : 'Fyll i om bolaget har ett sparat underskott',
    -t.previous_loss,
    <OverrideInput
      key="loss"
      id="override-loss"
      label="Underskott från tidigare år"
      value={t.previous_loss}
      overridden={t.previous_loss_overridden}
      onSave={(v) => update({ previous_loss_override: v })}
    />,
  ])

  return (
    <div className="space-y-6">
      {t.rates_estimated && (
        <p className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
          Skattesatserna för {data.rates.year} finns inte i Reknir ännu, så förra årets används. Kontrollera dem mot
          Skatteverket.
        </p>
      )}
      <section className="card space-y-3" aria-labelledby="tax-title">
        <h2 id="tax-title" className="text-lg font-semibold text-gray-900">
          Skatteberäkning
        </h2>
        <p className="text-sm text-gray-700">
          Bolagsskatten räknas på det skattemässiga resultatet, som inte alltid är samma sak som det bokförda. Reknir
          hämtar det mesta från bokföringen. Samma siffror hamnar i deklarationen (INK2S).
        </p>
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
              <tr>
                <th scope="col" className="px-3 py-2">Post</th>
                <th scope="col" className="px-3 py-2">Underlag</th>
                <th scope="col" className="px-3 py-2 text-right">Belopp, kr</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {rows.map(([label, source, value, input]) => (
                <tr key={label}>
                  <th scope="row" className="px-3 py-2 text-left font-normal">{label}</th>
                  <td className="px-3 py-2 text-gray-600">
                    {source && <span className="block">{source}</span>}
                    {input}
                  </td>
                  <td className="px-3 py-2 text-right font-mono">{formatAmount(value)}</td>
                </tr>
              ))}
              <tr className="font-semibold">
                <th scope="row" className="px-3 py-2 text-left">Skattemässigt resultat före periodiseringsfond</th>
                <td />
                <td className="px-3 py-2 text-right font-mono">{formatAmount(t.taxable_before_allocation)}</td>
              </tr>
              <tr>
                <th scope="row" className="px-3 py-2 text-left font-normal">− Avsättning till periodiseringsfond</th>
                <td className="px-3 py-2 text-gray-600">Ditt val nedan, högst {percent(Number(overview.profile?.periodiseringsfond_max_rate ?? 0.25))}</td>
                <td className="px-3 py-2 text-right font-mono">{formatAmount(-t.allocation)}</td>
              </tr>
              <tr className="font-semibold">
                <th scope="row" className="px-3 py-2 text-left">Skattepliktigt resultat</th>
                <td className="px-3 py-2 font-normal text-gray-600">
                  {formatAmount(t.taxable)}, avrundat nedåt till helt tiotal
                </td>
                <td className="px-3 py-2 text-right font-mono">{formatAmount(t.tax_base)}</td>
              </tr>
              <tr className="font-semibold">
                <th scope="row" className="px-3 py-2 text-left">Bolagsskatt, {percent(t.tax_rate)}</th>
                <td className="px-3 py-2 font-normal text-gray-600">Bokförs på 8910 mot 2512 Beräknad inkomstskatt</td>
                <td className="px-3 py-2 text-right font-mono">{formatAmount(t.tax)}</td>
              </tr>
            </tbody>
          </table>
        </div>
        {(data.notes ?? []).map((note) => (
          <p key={note} className="text-sm text-amber-800">
            {note}
          </p>
        ))}
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="card space-y-4" aria-labelledby="pfond-title">
          <h2 id="pfond-title" className="text-lg font-semibold text-gray-900">
            Periodiseringsfond
          </h2>
          <p className="text-sm text-gray-700">
            Med en periodiseringsfond skjuter bolaget upp skatten på upp till 25 % av överskottet. Fonden måste återföras
            och beskattas senast det sjätte året efter. Så länge den finns tas en liten schablonintäkt upp till
            beskattning varje år.
          </p>
          <FundChoice legend={`Avsättning för ${fy.label}`} tax={t} onUpdate={update} />
          {t.allocation > 0 && (
            <p className="text-sm text-gray-600">
              Bokförs: debet 8811 Avsättning till periodiseringsfond, kredit {t.fund_account} Periodiseringsfond{' '}
              {fy.label}.
            </p>
          )}
          <div>
            <h3 className="mb-2 font-medium text-gray-900">Fonder som redan finns</h3>
            {data.funds.length === 0 ? (
              <p className="text-sm text-gray-600">Inga periodiseringsfonder.</p>
            ) : (
              <table className="min-w-full text-sm">
                <thead className="text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
                  <tr>
                    <th scope="col" className="py-1">Fond</th>
                    <th scope="col" className="py-1 text-right">Belopp</th>
                    <th scope="col" className="py-1">Återförs senast</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200">
                  {data.funds.map((f) => (
                    <tr key={f.account_number}>
                      <th scope="row" className="py-2 text-left font-normal">
                        {f.account_number} {f.name}
                      </th>
                      <td className="py-2 text-right font-mono">{formatAmount(f.balance)}</td>
                      <td className="py-2">
                        {f.mandatory ? (
                          <Chip tone="amber">Återförs i år</Chip>
                        ) : !f.reversible ? (
                          f.reverse_by_year ? `Bokslut ${f.reverse_by_year}` : '–'
                        ) : (
                          <span className="flex flex-wrap items-center gap-2">
                            {f.reverse_by_year ? `Bokslut ${f.reverse_by_year}` : '–'}
                            <label className="flex items-center gap-1 text-xs text-gray-600">
                              <input
                                type="checkbox"
                                checked={f.reverse}
                                onChange={(e) => update({ voluntary_reversals: reversalsAfter(f, e.target.checked) })}
                              />
                              Återför i år
                            </label>
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {voluntaryFunds.length > 1 && (
              <p className="mt-2 text-sm text-gray-600">
                Den äldsta fonden återförs alltid först. Väljer du en nyare fond följer de äldre med.
              </p>
            )}
            {data.funds.length > 0 && !data.funds.some((f) => f.mandatory) && (
              <p className="mt-2 text-sm text-gray-600">Ingen fond behöver återföras i år. Reknir påminner när det är dags.</p>
            )}
          </div>
        </section>

        <section className="card space-y-3" aria-labelledby="year-result-title">
          <h2 id="year-result-title" className="text-lg font-semibold text-gray-900">
            Årets resultat
          </h2>
          <dl className="divide-y divide-gray-100 text-sm">
            <div className="flex justify-between py-2">
              <dt>Resultat efter justeringar</dt>
              <dd className="font-mono">{formatKr(t.result_after_adjustments)}</dd>
            </div>
            {!!pension?.to_book && (
              <div className="flex justify-between py-2">
                <dt>Särskild löneskatt på pensionskostnader</dt>
                <dd className="font-mono">{formatKr(-pension.to_book)}</dd>
              </div>
            )}
            {!!t.fund_reversals && (
              <div className="flex justify-between py-2">
                <dt>Återföring av periodiseringsfonder</dt>
                <dd className="font-mono">{formatKr(t.fund_reversals)}</dd>
              </div>
            )}
            <div className="flex justify-between py-2">
              <dt>Avsättning till periodiseringsfond</dt>
              <dd className="font-mono">{formatKr(-t.allocation)}</dd>
            </div>
            <div className="flex justify-between py-2">
              <dt>Skatt på årets resultat</dt>
              <dd className="font-mono">{formatKr(-(t.tax ?? 0))}</dd>
            </div>
            <div className="flex justify-between py-2 text-base font-semibold">
              <dt>Årets resultat</dt>
              <dd className="font-mono">{formatKr(data.final_result)}</dd>
            </div>
          </dl>
          <p className="text-sm text-gray-600">
            Förs till 2099 Årets resultat. På årsstämman bestämmer ägarna om vinsten ska delas ut eller sparas i bolaget.
          </p>
          {data.control_balance &&
            (data.control_balance.needed ? (
              <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
                <p>
                  <strong>Eget kapital kan vara förbrukat.</strong> Eget kapital efter bokslutet är{' '}
                  {formatKr(data.control_balance.equity)}
                  {reservesText}, mindre än hälften av aktiekapitalet på{' '}
                  {formatKr(data.control_balance.share_capital)}. Styrelsen kan behöva upprätta en
                  kontrollbalansräkning. Tala med en revisor.
                </p>
              </div>
            ) : (
              <div className="flex items-start gap-2 rounded-md border border-green-200 bg-green-50 p-3 text-sm text-green-900">
                <CheckCircle2 className="mt-0.5 h-4 w-4 flex-shrink-0 text-green-600" aria-hidden="true" />
                <p>
                  <strong>Ingen kontrollbalansräkning behövs.</strong> Eget kapital efter bokslutet är{' '}
                  {formatKr(data.control_balance.equity)}
                  {reservesText}. Det är minst hälften av aktiekapitalet på{' '}
                  {formatKr(data.control_balance.share_capital)}.
                </p>
              </div>
            ))}
        </section>
      </div>

      <StepFooter onBack={onBack} onNext={onNext} nextLabel="Nästa: Granska" />
    </div>
  )
}
