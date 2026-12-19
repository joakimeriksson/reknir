import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ClipboardCheck } from 'lucide-react'
import { yearEndApi } from '@/services/api'
import { useFiscalYear } from '@/contexts/FiscalYearContext'
import type { FiscalYear, YearClosingStatus } from '@/types'

/** On the dashboard: the oldest year that has ended but has no completed closing. */
export default function YearEndPrompt({ companyId }: { companyId: number }) {
  const { fiscalYears, setSelectedFiscalYear } = useFiscalYear()
  const navigate = useNavigate()
  const [statuses, setStatuses] = useState<YearClosingStatus[] | null>(null)

  useEffect(() => {
    yearEndApi
      .statuses(companyId)
      .then((r) => setStatuses(r.data))
      .catch(() => setStatuses(null))
  }, [companyId, fiscalYears])

  if (!statuses) return null
  const byId = Object.fromEntries(statuses.map((s) => [s.fiscal_year_id, s]))
  const today = new Date().toISOString().slice(0, 10)
  const due: FiscalYear | undefined = [...fiscalYears]
    .sort((a, b) => a.start_date.localeCompare(b.start_date))
    .find((fy) => fy.end_date < today && !fy.is_closed && byId[fy.id]?.status !== 'completed')
  if (!due) return null
  const status = byId[due.id]

  return (
    <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-sky-200 bg-sky-50 p-4">
      <div className="flex items-start gap-3">
        <ClipboardCheck className="mt-0.5 h-6 w-6 flex-shrink-0 text-sky-700" aria-hidden="true" />
        <div>
          <p className="font-semibold text-sky-900">Räkenskapsåret {due.label} är slut</p>
          <p className="text-sm text-sky-800">
            {status?.status === 'in_progress'
              ? `Bokslutet pågår, steg ${status.current_step} av 5.`
              : 'Gör bokslutet: kontroller, avskrivningar, skatt och deklarationsunderlag i fem steg.'}
          </p>
        </div>
      </div>
      <button
        type="button"
        onClick={() => {
          setSelectedFiscalYear(due)
          navigate('/year-end')
        }}
        className="btn btn-primary min-h-[44px]"
      >
        {status?.status === 'in_progress' ? 'Fortsätt bokslut' : 'Gör bokslut'}
      </button>
    </div>
  )
}
