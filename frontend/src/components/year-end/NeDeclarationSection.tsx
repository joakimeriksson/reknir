import { useEffect, useState } from 'react'
import { ArrowRight } from 'lucide-react'
import type { ClosingOverview, ClosingTaxComputation, ClosingUpdateInput } from '@/types'
import { formatAmount, formatKr, parseAmount } from '@/utils/format'
import FundChoice from './FundChoice'
import TaxAdjustmentFields from './TaxAdjustmentFields'
import { longDate } from './helpers'

interface Props {
  overview: ClosingOverview
  tax: ClosingTaxComputation
  onUpdate: (input: ClosingUpdateInput) => void
}

function percent(rate: number): string {
  return `${(Number(rate) * 100).toLocaleString('sv-SE', { maximumFractionDigits: 2 })} %`
}

/** One amount from last year's papers: the label, the field and where to find the figure. */
function AmountRow({
  id,
  label,
  hint,
  value,
  overridden,
  carriedFrom,
  onSave,
}: {
  id: string
  label: string
  hint: string
  value: number
  overridden: boolean
  carriedFrom?: string | null // last year's label, when Reknir knows the figure from that closing
  onSave: (value: number | null) => void
}) {
  const shown = overridden || value ? formatAmount(value) : ''
  const [text, setText] = useState(shown)
  const [invalid, setInvalid] = useState(false)
  useEffect(() => setText(shown), [shown])

  const save = () => {
    if (text === shown) return setInvalid(false)
    const parsed = text.trim() === '' ? null : parseAmount(text)
    const bad = text.trim() !== '' && (parsed === null || parsed < 0)
    setInvalid(bad)
    if (bad) return
    // an emptied field shows Reknir's own figure again, also when that figure is unchanged
    if (parsed === null) setText(shown)
    onSave(parsed)
  }

  return (
    <div className="grid items-center gap-x-4 gap-y-1 py-3 sm:grid-cols-[minmax(0,1fr)_9rem_minmax(0,1.2fr)]">
      <label htmlFor={id} className="text-sm font-medium text-gray-900">
        {label}
      </label>
      <input
        id={id}
        inputMode="decimal"
        value={text}
        placeholder="0"
        aria-describedby={`${id}-hint`}
        aria-invalid={invalid}
        onChange={(e) => setText(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => e.key === 'Enter' && save()}
        className="input w-36 py-1 text-right font-mono text-sm"
      />
      <p id={`${id}-hint`} className={`text-sm ${invalid ? 'text-red-700' : 'text-gray-600'}`}>
        {invalid ? (
          'Skriv ett belopp utan minustecken, till exempel 12 500.'
        ) : carriedFrom && !overridden ? (
          `Hämtat från bokslutet ${carriedFrom}`
        ) : (
          <>
            {hint}
            {carriedFrom && overridden && (
              <button
                type="button"
                onClick={() => onSave(null)}
                className="ml-2 font-medium text-primary-700 underline"
              >
                Hämta från bokslutet {carriedFrom}
              </button>
            )}
          </>
        )}
      </p>
    </div>
  )
}

/** Steg 3 for enskild firma: the figures only the owner knows, and page 2 of the NE appendix. */
export default function NeDeclarationSection({ overview, tax, onUpdate }: Props) {
  const ne = tax.ne
  const category = tax.contribution_category
  if (!ne || !category) return null
  const overridden = tax.ne_overridden ?? {}
  const simplified = tax.simplified_accounts
  const pension = tax.pension_tax
  const carriedFrom = tax.ne_from_previous_closing
  const year = Number(overview.fiscal_year.end_date.slice(0, 4))
  const deadline = overview.deadlines.find((d) => d.kind === 'ne')
  const deficit = ne.R48 > 0
  const sumName = (value: number) => (value < 0 ? 'Underskott' : 'Överskott')

  // In the form's order. Sums are always shown, other rows when they are not 0.
  const rows: { row: string; label: string; value: number; sum?: boolean }[] = [
    { row: 'R12', label: 'Bokfört resultat', value: ne.R12, sum: true },
    { row: 'R13', label: 'Bokförda kostnader som inte ska dras av', value: ne.R13 },
    { row: 'R14', label: 'Bokförda intäkter som inte ska tas upp', value: -ne.R14 },
    { row: 'R24', label: 'Outnyttjat underskott från förra året', value: -ne.R24 },
    { row: 'R32', label: 'Återföring av periodiseringsfond', value: ne.R32 },
    { row: 'R33', label: `${sumName(ne.R33)} före avsättning till periodiseringsfond`, value: ne.R33, sum: true },
    { row: 'R34', label: 'Avsättning till periodiseringsfond', value: -ne.R34 },
    { row: 'R40', label: 'Avdrag för egenavgifter förra året', value: ne.R40 },
    { row: 'R41', label: 'Påförda egenavgifter enligt slutskattebesked', value: -ne.R41 },
    { row: 'R42', label: `${sumName(ne.R42)} före årets avdrag för egenavgifter`, value: ne.R42, sum: true },
    {
      row: 'R43',
      label: `Årets beräknade avdrag för egenavgifter (${percent(category.deduction_rate)})`,
      value: -ne.R43,
    },
  ]
  const visible = rows.filter((r) => r.sum || r.value !== 0)

  return (
    <>
      <section className="card space-y-6" aria-labelledby="ne-input-title">
        <div>
          <h2 id="ne-input-title" className="text-lg font-semibold text-gray-900">
            Uppgifter till din deklaration
          </h2>
          <p className="mt-1 text-sm text-gray-700">
            Inget av det här bokförs. Reknir använder uppgifterna för att fylla i NE-bilagan.
          </p>
        </div>

        <div>
          <h3 className="font-medium text-gray-900">Från förra året</h3>
          <p className="text-sm text-gray-600">Är det här firmans första år? Hoppa över den här delen.</p>
          <div className="mt-2 divide-y divide-gray-100 border-y border-gray-100">
            <AmountRow
              id="ne-r24"
              label="Underskott från förra året"
              hint="Ruta R48 i förra årets NE-bilaga"
              value={ne.R24}
              overridden={!!overridden.R24}
              carriedFrom={carriedFrom}
              onSave={(v) => onUpdate({ previous_loss_override: v })}
            />
            <AmountRow
              id="ne-r40"
              label="Avdrag för egenavgifter förra året"
              hint="Ruta R43 i förra årets NE-bilaga"
              value={ne.R40}
              overridden={!!overridden.R40}
              carriedFrom={carriedFrom}
              onSave={(v) => onUpdate({ ne_previous_self_employment_deduction: v })}
            />
            <AmountRow
              id="ne-r41"
              label="Egenavgifter du fick betala för förra året"
              hint="Står på ditt senaste slutskattebesked"
              value={ne.R41}
              overridden={!!overridden.R41}
              onSave={(v) => onUpdate({ ne_assessed_contributions: v })}
            />
            <AmountRow
              id="ne-r32"
              label="Periodiseringsfond som återförs i år"
              hint={`En fond från ${year - 6} måste återföras i år. Beloppet står i ruta R34 i det årets NE-bilaga.`}
              value={ne.R32}
              overridden={!!overridden.R32}
              onSave={(v) => onUpdate({ ne_fund_reversal: v })}
            />
          </div>
        </div>

        <div className="space-y-4">
          <div>
            <h3 className="font-medium text-gray-900">Ur årets bokföring</h3>
            <p className="text-sm text-gray-600">
              Reknir hittar kontona själv. Ta bort bocken om ett konto inte ska räknas med.
            </p>
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <div>
              <h4 className="mb-2 text-sm font-medium text-gray-900">Kostnader som inte är avdragsgilla (R13)</h4>
              <TaxAdjustmentFields kind="non_deductible" tax={tax} onUpdate={onUpdate} />
            </div>
            <div>
              <h4 className="mb-2 text-sm font-medium text-gray-900">Intäkter som inte är skattepliktiga (R14)</h4>
              <TaxAdjustmentFields kind="tax_free" tax={tax} onUpdate={onUpdate} />
            </div>
          </div>
        </div>

        <div className="space-y-4">
          <h3 className="font-medium text-gray-900">Årets val</h3>
          <div className="grid gap-6 lg:grid-cols-2">
            <div>
              <label htmlFor="ne-category" className="mb-2 block font-medium text-gray-900">
                Egenavgifter
              </label>
              <select
                id="ne-category"
                value={category.key}
                onChange={(e) => {
                  const key = e.target.value as typeof category.key
                  onUpdate({ ne_contribution_category: key === category.suggested ? null : key })
                }}
                aria-describedby="ne-category-hint"
                className="input w-full bg-white text-sm"
              >
                {(tax.contribution_categories ?? []).map((c) => (
                  <option key={c.key} value={c.key}>
                    {c.label} ({percent(c.contribution_rate)})
                  </option>
                ))}
              </select>
              <p id="ne-category-hint" className="mt-1 text-sm text-gray-600">
                {category.source === 'birth_year' && 'Föreslaget från ditt födelseår. '}
                {category.source === 'default' && 'Reknir vet inte vilken avgift som gäller dig, så kontrollera valet. '}
                Ändra om du har haft hel ålderspension hela året eller hel sjuk- eller aktivitetsersättning under en del
                av året, eller om du bara arbetar lite i firman (passiv).
              </p>
            </div>
            <div className="space-y-2">
              <FundChoice legend="Periodiseringsfond" tax={tax} onUpdate={onUpdate} />
              <p className="text-sm text-gray-600">
                Frivilligt. Du skjuter upp skatten på högst 30 % av överskottet i högst sex år. Skriv upp beloppet:
                Reknir påminner inte om fonden när den ska återföras.
              </p>
            </div>
            {simplified && (
              <fieldset>
                <legend className="mb-2 font-medium text-gray-900">Årsbokslut</legend>
                <div className="space-y-1">
                  {[
                    { value: true, label: 'Förenklat årsbokslut' },
                    { value: false, label: 'Vanligt årsbokslut' },
                  ].map((o) => (
                    <label key={o.label} className="flex items-center gap-2 text-sm">
                      <input
                        type="radio"
                        name="ne-simplified"
                        checked={simplified.value === o.value}
                        onChange={() =>
                          onUpdate({ ne_simplified_accounts: o.value === simplified.suggested ? null : o.value })
                        }
                      />
                      {o.label}
                    </label>
                  ))}
                </div>
                <p className="mt-1 text-sm text-gray-600">
                  Förenklat får du göra om firman normalt omsätter högst 3 miljoner kronor om året. I år är omsättningen{' '}
                  {formatKr(simplified.turnover)}. Valet påverkar var skatteskulder hamnar i NE-bilagan.
                </p>
                {simplified.value && !simplified.suggested && (
                  <p className="mt-1 text-sm text-amber-800">
                    Omsättningen är högre än 3 miljoner i år. Förenklat årsbokslut går bara om det är ett undantag.
                  </p>
                )}
              </fieldset>
            )}
          </div>
        </div>
      </section>

      <section className="card space-y-4" aria-labelledby="ne-page2-title">
        <div>
          <h2 id="ne-page2-title" className="text-lg font-semibold text-gray-900">
            NE-bilagan, sidan 2
          </h2>
          <p className="mt-1 text-sm text-gray-700">
            Så räknas överskottet fram, i samma ordning som på blanketten. Summor visas alltid, andra rader när de inte
            är 0.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
              <tr>
                <th scope="col" className="w-16 px-3 py-2">Ruta</th>
                <th scope="col" className="px-3 py-2">Uppgift</th>
                <th scope="col" className="px-3 py-2 text-right">Belopp, kr</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {visible.map((r) => (
                <tr key={r.row} className={r.sum ? 'font-medium text-gray-900' : 'text-gray-700'}>
                  <td className="px-3 py-2 font-mono font-normal text-gray-500">{r.row}</td>
                  <th scope="row" className="px-3 py-2 text-left font-[inherit]">{r.label}</th>
                  <td className="px-3 py-2 text-right font-mono">{formatAmount(r.value)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot className="border-t-2 border-gray-300 text-base font-semibold">
              <tr>
                <td className="px-3 py-2 font-mono text-sm font-normal text-gray-500">{deficit ? 'R48' : 'R47'}</td>
                <th scope="row" className="px-3 py-2 text-left">{deficit ? 'Underskott' : 'Överskott'}</th>
                <td className="px-3 py-2 text-right font-mono">{formatAmount(deficit ? -ne.R48 : ne.R47)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
        {category.below_floor && (
          <p className="text-sm text-gray-600">
            Överskottet i R42 är under 1 000 kr. Då betalar du inga egenavgifter, så det blir inget avdrag i R43.
          </p>
        )}
        {tax.ink1 && (ne.R47 > 0 || deficit) && (
          <p className="flex items-start gap-2 rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900">
            <ArrowRight className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
            <span>
              Beloppet förs till <strong>Inkomstdeklaration 1, punkt {tax.ink1.point}</strong> {tax.ink1.label}:{' '}
              {formatKr(deficit ? ne.R48 : ne.R47)}.
              {deficit && ' Nästa år drar du av underskottet i ruta R24.'}
            </span>
          </p>
        )}
        {pension && (
          <p className="text-sm text-gray-700">
            Firman har betalat tjänstepension för anställda. Särskild löneskatt, {percent(pension.rate)} av{' '}
            {formatKr(pension.base)}, är {formatKr(pension.tax)}.{' '}
            {pension.to_book > 0 &&
              `Reknir bokför ${formatKr(pension.to_book)} på 7533 mot 2018 Egna insättningar, eftersom du betalar den privat tillsammans med din egen skatt. `}
            Fyll i underlaget i din Inkomstdeklaration 1.
          </p>
        )}
        <div className="space-y-1 text-sm text-gray-600">
          <p>
            Räntefördelning och expansionsfond räknar Reknir inte på. Positiv räntefördelning och expansionsfond är
            frivilliga, men negativ räntefördelning är tvingande. Har firman stora skulder kontrollerar du det med
            Skatteverkets hjälpblankett SKV 2196.
          </p>
          {deadline && <p>Deklarationen lämnas senast {longDate(deadline.due)}.</p>}
        </div>
      </section>
    </>
  )
}
