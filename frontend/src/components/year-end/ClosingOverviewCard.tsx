import { Link } from 'react-router-dom'
import { AlertTriangle, Info } from 'lucide-react'
import type { ClosingOverview, Deadline } from '@/types'
import { COMPANY_FORM_LABELS } from '@/utils/companyForm'
import Chip from './Chip'
import { basisLabel, isSoleTrader, longDate, periodText, vatLabel } from './helpers'

const KIND_TAG: Record<Deadline['kind'], string> = {
  vat: 'Moms',
  ink2: 'Skatt',
  ne: 'Skatt',
  annual_report: 'Bolagsverket',
  annual_meeting: 'Stämma',
}

function statusChip(overview: ClosingOverview) {
  switch (overview.status) {
    case 'in_progress':
      return (
        <Chip tone="blue">
          Bokslut pågår, steg {overview.current_step} av {overview.steps.length}
        </Chip>
      )
    case 'completed':
      return <Chip tone="green">Bokslut klart</Chip>
    case 'closed_elsewhere':
      return <Chip tone="gray">Stängt i annat program</Chip>
    default:
      return <Chip tone="amber">Bokslut ej påbörjat</Chip>
  }
}

interface Props {
  overview: ClosingOverview
  starting: boolean
  onStart: () => void
}

export default function ClosingOverviewCard({ overview, starting, onStart }: Props) {
  const fy = overview.fiscal_year
  const ef = isSoleTrader(overview)
  const endYear = Number(fy.end_date.slice(0, 4))
  const nextLabel = fy.start_date.slice(5) === '01-01' ? String(endYear + 1) : `${endYear}/${endYear + 1}`
  const steps = [
    'Reknir kontrollerar bokföringen. Du stämmer av bank och skattekonto mot kontoutdragen per ' +
      longDate(fy.end_date) +
      '.',
    'Avskrivningar från anläggningsregistret och periodiseringar, så att intäkter och kostnader hamnar på rätt år.',
    ef
      ? 'Årets resultat förs till eget kapital. Skatten räknas i NE-bilagan, så ingen skatt bokförs.'
      : 'Bolagsskatt och periodiseringsfond räknas fram. Du ser hur de påverkar årets resultat.',
    'Exakt vad som kommer att bokföras och vad som händer på det nya årets första dag. Inget är bokfört förrän du slutför.',
    `Bokslutet bokförs i serie B, ${fy.label} låses och ${nextLabel} får rätt ingående balanser.`,
  ]
  const canStart = overview.profile !== null && !fy.is_closed

  return (
    <div className="space-y-6">
      <section className="card space-y-4" aria-labelledby="closing-status-title">
        <div className="flex flex-wrap items-center gap-3">
          <h2 id="closing-status-title" className="text-xl font-semibold text-gray-900">
            Räkenskapsår {fy.label}
          </h2>
          {statusChip(overview)}
        </div>
        <p className="text-gray-700">
          {periodText(fy.start_date, fy.end_date)}.{' '}
          {overview.year_ended
            ? 'Året är slut, så bokslutet kan göras nu. Det tar ungefär en timme om bokföringen är à jour.'
            : `Året är inte slut än. Du kan förbereda stegen, men bokslutet kan slutföras först efter ${longDate(fy.end_date)}.`}
        </p>
        <div className="flex flex-wrap gap-2">
          {overview.profile ? (
            <Chip tone="blue">{overview.profile.label}</Chip>
          ) : (
            <Chip tone="amber">Bolagsform saknas</Chip>
          )}
          <Chip tone="gray">{basisLabel(overview)}</Chip>
          <Chip tone="gray">{vatLabel(overview)}</Chip>
          {overview.profile?.form === 'limited_company' && <Chip tone="gray">Regelverk K2</Chip>}
        </div>
        {overview.profile === null ? (
          <div className="flex items-start gap-3 rounded-md border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
            <AlertTriangle className="mt-0.5 h-5 w-5 flex-shrink-0 text-amber-600" aria-hidden="true" />
            <p>
              <strong>Välj bolagsform först.</strong> Den styr vilka konton för eget kapital som används, om skatt ska
              bokföras och vilken deklaration som tas fram.
              {overview.suggested_company_form &&
                ` Organisationsnumret tyder på ${COMPANY_FORM_LABELS[overview.suggested_company_form].toLowerCase()}.`}{' '}
              <Link to="/settings" className="font-medium underline">
                Öppna Företagsinställningar
              </Link>
            </p>
          </div>
        ) : (
          <p className="text-sm text-gray-600">
            Uppgifterna styr vad bokslutet gör, till exempel om skatt ska bokföras. Ändra dem under{' '}
            <Link to="/settings" className="font-medium text-primary-700 underline">
              Företagsinställningar
            </Link>
            .
          </p>
        )}
        {canStart && (
          <button
            type="button"
            onClick={onStart}
            disabled={starting}
            className="btn btn-primary min-h-[44px] text-base disabled:opacity-50"
          >
            {starting ? 'Startar…' : overview.status === 'in_progress' ? 'Fortsätt bokslut' : 'Starta bokslut'}
          </button>
        )}
      </section>

      <section className="space-y-3" aria-labelledby="closing-how-title">
        <h2 id="closing-how-title" className="text-lg font-semibold text-gray-900">
          Så går bokslutet till
        </h2>
        <ol className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-5">
          {overview.steps.map((step, i) => (
            <li key={step.key} className="card space-y-2 p-5">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary-100 font-semibold text-primary-800">
                {step.number}
              </span>
              <h3 className="font-semibold text-gray-900">{step.label}</h3>
              <p className="text-sm text-gray-600">{steps[i]}</p>
            </li>
          ))}
        </ol>
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="card space-y-3" aria-labelledby="closing-after-title">
          <h2 id="closing-after-title" className="text-lg font-semibold text-gray-900">
            Efter bokslutet
          </h2>
          <ul className="list-disc space-y-2 pl-5 text-sm text-gray-700">
            {ef ? (
              <>
                <li>
                  <strong>NE-bilagan:</strong> Reknir visar fälten och skapar en SRU-fil. Bilagan lämnas med din egen
                  inkomstdeklaration.
                </li>
                <li>
                  <strong>Skatteplanering</strong> som periodiseringsfond och egenavgifter görs i NE-bilagan, inte i
                  bokföringen.
                </li>
              </>
            ) : (
              <>
                <li>
                  <strong>Deklaration (INK2):</strong> Reknir visar fälten att fylla i och skapar SRU-filer för
                  Skatteverkets filöverföring.
                </li>
                <li>
                  <strong>Årsstämma:</strong> bokför stämmans beslut om vinsten (utdelning eller balanseras).
                </li>
                <li>
                  <strong>Årsredovisning (K2):</strong> kommer i en senare version av Reknir.
                </li>
              </>
            )}
          </ul>
          <p className="flex items-start gap-2 rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
            <Info className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
            <span>
              <strong>Tips:</strong>{' '}
              {overview.company.accounting_basis === 'cash'
                ? 'Med kontantmetoden ska obetalda fakturor bokföras på det gamla året innan du lämnar momsdeklarationen för årets sista period. Det görs i första steget.'
                : 'Lämna momsdeklarationen för årets sista period innan du gör bokslutet, så att momskontona är avräknade.'}
            </span>
          </p>
        </section>

        <section className="card space-y-3" aria-labelledby="closing-deadlines-title">
          <h2 id="closing-deadlines-title" className="text-lg font-semibold text-gray-900">
            Deadlines för {fy.label}
          </h2>
          {overview.deadlines.length === 0 ? (
            <p className="text-sm text-gray-600">Deadlines visas när bolagsformen är vald.</p>
          ) : (
            <ul className="space-y-2">
              {overview.deadlines.map((d) => (
                <li
                  key={d.kind}
                  className={`flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2 text-sm ${
                    d.status === 'done'
                      ? 'border-green-200 bg-green-50 text-green-800'
                      : d.status === 'past'
                        ? 'border-red-200 bg-red-50 text-red-800'
                        : 'border-gray-200 bg-gray-50 text-gray-800'
                  }`}
                >
                  <span>
                    <span className="mr-2 inline-block w-24 text-xs font-semibold uppercase tracking-wide opacity-70">
                      {KIND_TAG[d.kind]}
                    </span>
                    {d.title}
                  </span>
                  <span className="whitespace-nowrap font-mono">
                    {d.due}{' '}
                    <span className="opacity-70">
                      (
                      {d.status === 'done'
                        ? 'klar'
                        : d.days_left < 0
                          ? `${-d.days_left} dagar sen`
                          : d.days_left === 0
                            ? 'idag'
                            : `om ${d.days_left} dagar`}
                      )
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p className="text-xs text-gray-500">
            Beräknade från räkenskapsåret och bolagsformen. En deadline blir grön när du markerat den som klar.
          </p>
        </section>
      </div>
    </div>
  )
}
