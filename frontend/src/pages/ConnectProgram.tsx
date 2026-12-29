import { ReactNode, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { AlertCircle, Bot, Info, Loader2, Lock } from 'lucide-react'
import { oauthApi } from '@/services/api'
import { useAuth } from '@/contexts/AuthContext'
import { useCompany } from '@/contexts/CompanyContext'
import { companyFormLabel } from '@/utils/companyForm'
import { getErrorMessage } from '@/utils/errors'
import { rememberPage } from '@/utils/returnTo'
import type { ConnectionLevel, ConnectionRequest } from '@/types'

const LEVELS: { value: ConnectionLevel; label: string; description: string }[] = [
  { value: 'read', label: 'Läsa', description: 'Kan läsa och svara på frågor, men inte lägga förslag.' },
  {
    value: 'propose',
    label: 'Läsa och föreslå',
    description: 'Kan också lägga förslag. Inget bokförs förrän någon har godkänt det i Reknir.',
  },
]

function Choice({ type, checked, onChange, label, description }: {
  type: 'checkbox' | 'radio'
  checked: boolean
  onChange: () => void
  label: string
  description: string
}) {
  return (
    <label
      className={`flex items-start gap-3 p-3 rounded-lg border cursor-pointer ${
        checked ? 'border-primary-500 bg-primary-50' : 'border-gray-200'
      }`}
    >
      <input type={type} name={type === 'radio' ? 'level' : undefined} checked={checked} onChange={onChange} className="mt-1" />
      <span>
        <span className="block text-sm font-medium text-gray-900">{label}</span>
        <span className="block text-xs text-gray-500">{description}</span>
      </span>
    </label>
  )
}

/** An AI program sends the person here to be let in to Reknir. The address has everything about the request. */
export default function ConnectProgram() {
  const [query] = useSearchParams()
  const { user, logout } = useAuth()
  const { companies } = useCompany()
  const [request, setRequest] = useState<ConnectionRequest | null>(null)
  const [refused, setRefused] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [chosenCompanies, setChosenCompanies] = useState<number[] | null>(null)
  const [chosenLevel, setChosenLevel] = useState<ConnectionLevel | null>(null)
  const [state, setState] = useState<'open' | 'sending' | 'done'>('open')

  useEffect(() => {
    oauthApi
      .get(Object.fromEntries(query))
      .then((response) => setRequest(response.data))
      .catch((err) => setRefused(getErrorMessage(err, 'Reknir svarar inte. Försök igen om en stund.')))
  }, [query])

  // Until the person has chosen: what the program may do today. The first time no company is chosen, not even the only
  // one, so that nobody lets a program in with a single click on a link
  const companyIds = chosenCompanies ?? request?.current?.company_ids ?? []
  const level = chosenLevel ?? (request?.current?.access_level === 'read' ? 'read' : 'propose')

  const decide = async (allow: boolean) => {
    setState('sending')
    setError(null)
    try {
      const response = await oauthApi.decide({
        ...Object.fromEntries(query),
        allow,
        company_ids: companyIds,
        access_level: level,
      })
      setState('done')
      window.location.assign(response.data.redirect_to)
    } catch (err) {
      setError(getErrorMessage(err, 'Det gick inte. Försök igen.'))
      setState('open')
    }
  }

  const page = (content: ReactNode) => (
    <div className="min-h-screen bg-gray-50 flex flex-col items-center justify-center p-4">
      <p className="text-2xl font-bold text-primary-600 mb-4" style={{ fontFamily: "'MedievalSharp', serif" }}>
        REKNIR
      </p>
      <div className="card max-w-lg w-full">{content}</div>
    </div>
  )

  const switchAccount = (
    <button
      type="button"
      className="underline"
      onClick={() => {
        rememberPage()
        logout()
      }}
    >
      Byt konto
    </button>
  )

  if (refused) {
    return page(
      <div className="text-center">
        <AlertCircle className="w-12 h-12 text-amber-600 mx-auto mb-4" />
        <h1 className="text-xl font-bold mb-2">Programmet kan inte anslutas</h1>
        <p className="text-gray-600 break-words">{refused}</p>
        <p className="text-xs text-gray-500 mt-6">
          Du är inloggad som {user?.email}. {switchAccount}
        </p>
      </div>,
    )
  }
  if (!request) return page(<Loader2 className="h-8 w-8 text-primary-600 animate-spin mx-auto" aria-label="Laddar" />)
  if (state === 'done') {
    return page(
      <p className="text-center text-gray-600">Du skickas tillbaka till {request.client_name}. Sedan kan du stänga den här sidan.</p>,
    )
  }

  return page(
    <>
      <div className="flex items-start gap-4 mb-6">
        <div className="w-12 h-12 rounded-full bg-primary-100 flex items-center justify-center flex-shrink-0">
          <Bot className="w-7 h-7 text-primary-600" />
        </div>
        <div className="min-w-0">
          <h1 className="text-2xl font-bold break-words">{request.client_name} vill ansluta till Reknir</h1>
          <p className="text-sm text-gray-600 mt-1 break-words">
            Programmet kallar sig {request.client_name}.{' '}
            {request.is_this_computer ? (
              <>Det finns på <span className="font-semibold text-gray-900">datorn som du använder nu</span>.</>
            ) : (
              <>Svaret skickas till <span className="font-semibold text-gray-900">{request.host}</span>.</>
            )}{' '}
            Fortsätt bara om det var du som startade anslutningen.
          </p>
        </div>
      </div>

      {request.current && (
        <p className="flex gap-2 mb-6 p-3 rounded-lg bg-primary-50 text-sm text-gray-700">
          <Info className="w-4 h-4 mt-0.5 flex-shrink-0 text-primary-600" />
          Programmet har varit anslutet förut. Det du väljer här ersätter det som gäller i dag.
        </p>
      )}

      <fieldset className="mb-6">
        <legend className="font-semibold mb-2">Vilka företag gäller det?</legend>
        <div className="space-y-2">
          {companies.map((company) => {
            const checked = companyIds.includes(company.id)
            return (
              <Choice
                key={company.id}
                type="checkbox"
                checked={checked}
                onChange={() =>
                  setChosenCompanies(checked ? companyIds.filter((id) => id !== company.id) : [...companyIds, company.id])
                }
                label={company.name}
                description={companyFormLabel(company.company_form)}
              />
            )
          })}
        </div>
      </fieldset>

      <fieldset className="mb-6">
        <legend className="font-semibold mb-2">Vad får AI:n göra?</legend>
        <div className="space-y-2">
          {LEVELS.map((choice) => (
            <Choice
              key={choice.value}
              type="radio"
              checked={level === choice.value}
              onChange={() => setChosenLevel(choice.value)}
              label={choice.label}
              description={choice.description}
            />
          ))}
        </div>
      </fieldset>

      <ul className="space-y-2 mb-6 text-sm text-gray-600">
        <li className="flex gap-2">
          <Lock className="w-4 h-4 mt-0.5 flex-shrink-0 text-gray-500" />
          AI:n kan aldrig bokföra själv, och den får inte veta ditt lösenord.
        </li>
        <li className="flex gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0 text-amber-600" />
          Det AI:n läser skickas till företaget bakom den, även kvitton och kundnamn.
        </li>
      </ul>

      {error && <p className="mb-4 p-3 rounded-lg bg-red-50 text-sm text-red-700">{error}</p>}
      <div className="flex gap-3">
        <button className="btn btn-secondary flex-1" onClick={() => decide(false)} disabled={state === 'sending'}>
          Neka
        </button>
        <button
          className="btn btn-primary flex-1"
          onClick={() => decide(true)}
          disabled={state === 'sending' || companyIds.length === 0}
        >
          Tillåt
        </button>
      </div>
      {companyIds.length === 0 && <p className="text-sm text-gray-600 mt-2 text-right">Välj minst ett företag.</p>}
      <p className="text-xs text-gray-500 mt-4 text-center">
        Du är inloggad som {user?.email}. {switchAccount}. Du kan stänga av programmet under Användare när du vill.
      </p>
    </>,
  )
}
