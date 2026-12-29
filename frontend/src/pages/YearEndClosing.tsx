import { useCallback, useEffect, useState } from 'react'
import { yearEndApi } from '@/services/api'
import { useCompany } from '@/contexts/CompanyContext'
import { useFiscalYear } from '@/contexts/FiscalYearContext'
import { useToast } from '@/contexts/ToastContext'
import FiscalYearSelector from '@/components/FiscalYearSelector'
import StepBar from '@/components/year-end/StepBar'
import ClosingOverviewCard from '@/components/year-end/ClosingOverviewCard'
import ChecksStep from '@/components/year-end/ChecksStep'
import AdjustmentsStep from '@/components/year-end/AdjustmentsStep'
import TaxStep from '@/components/year-end/TaxStep'
import ReviewStep from '@/components/year-end/ReviewStep'
import CompleteStep from '@/components/year-end/CompleteStep'
import ClosedView from '@/components/year-end/ClosedView'
import Chip from '@/components/year-end/Chip'
import FiscalYearDocuments from '@/components/year-end/FiscalYearDocuments'
import { basisLabel, vatLabel } from '@/components/year-end/helpers'
import type { ClosingOverview } from '@/types'
import { getErrorMessage } from '@/utils/errors'

export default function YearEndClosing() {
  const { selectedCompany } = useCompany()
  const { selectedFiscalYear, loadFiscalYears } = useFiscalYear()
  const { showToast } = useToast()
  const [overview, setOverview] = useState<ClosingOverview | null>(null)
  // 0 = the overview page; 1-5 = a step of the guide
  const [view, setView] = useState(0)
  const [starting, setStarting] = useState(false)

  const load = useCallback(async () => {
    if (!selectedFiscalYear) return
    try {
      const r = await yearEndApi.overview(selectedFiscalYear.id)
      setOverview(r.data)
      return r.data
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte läsa bokslutet'), 'error')
    }
  }, [selectedFiscalYear, showToast])

  useEffect(() => {
    setView(0)
    load()
  }, [load])

  const go = async (step: number) => {
    setView(step)
    window.scrollTo({ top: 0 })
    if (overview && overview.status === 'in_progress' && step >= 1) {
      try {
        const r = await yearEndApi.update(overview.fiscal_year.id, { current_step: step })
        setOverview(r.data)
      } catch {
        // the step is only a bookmark; a failed save is not worth an error
      }
    }
  }

  const start = async () => {
    if (!overview) return
    setStarting(true)
    try {
      const r =
        overview.status === 'in_progress' ? { data: overview } : await yearEndApi.start(overview.fiscal_year.id)
      setOverview(r.data)
      setView(Math.max(r.data.current_step, 1))
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte starta bokslutet'), 'error')
    } finally {
      setStarting(false)
    }
  }

  const afterClose = (next: ClosingOverview) => {
    setOverview(next)
    setView(0)
    if (selectedCompany) loadFiscalYears(selectedCompany.id)
  }

  if (!selectedCompany) return <p className="text-gray-600">Välj ett företag.</p>
  if (!selectedFiscalYear) return <p className="text-gray-600">Lägg upp ett räkenskapsår först.</p>

  const fy = overview?.fiscal_year
  const inGuide = overview?.status === 'in_progress' && view >= 1
  const done = overview?.status === 'completed' || overview?.status === 'closed_elsewhere'
  const step3 = overview?.steps.find((s) => s.number === 3)?.label ?? 'Skatt och resultat'

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-3xl font-bold">{inGuide || done ? `Bokslut ${fy?.label}` : 'Bokslut'}</h1>
            {overview?.status === 'completed' && <Chip tone="green">Stängt</Chip>}
          </div>
          {overview && (inGuide || done) && (
            <p className="mt-1 text-gray-600">
              {overview.company.name} · {overview.profile?.label ?? 'Bolagsform saknas'} · {basisLabel(overview)} ·{' '}
              {vatLabel(overview)}
            </p>
          )}
        </div>
        <FiscalYearSelector />
      </div>

      {!overview ? (
        <p className="text-gray-500">Laddar…</p>
      ) : done ? (
        <ClosedView overview={overview} onChanged={afterClose} />
      ) : !inGuide ? (
        <ClosingOverviewCard overview={overview} starting={starting} onStart={start} />
      ) : (
        <>
          <StepBar steps={overview.steps} current={view} reachable={overview.steps.length} onSelect={go} />
          {view === 1 && <ChecksStep overview={overview} onBack={() => setView(0)} onNext={() => go(2)} onChanged={load} />}
          {view === 2 && <AdjustmentsStep overview={overview} nextLabel={step3} onBack={() => go(1)} onNext={() => go(3)} />}
          {view === 3 && <TaxStep overview={overview} onBack={() => go(2)} onNext={() => go(4)} />}
          {view === 4 && <ReviewStep overview={overview} onBack={() => go(3)} onNext={() => go(5)} />}
          {view === 5 && <CompleteStep overview={overview} onBack={() => go(4)} onCompleted={afterClose} />}
        </>
      )}

      {/* Right after a change of company, the selected year can still be the other company's */}
      {!inGuide && selectedFiscalYear.company_id === selectedCompany.id && (
        <FiscalYearDocuments key={selectedFiscalYear.id} fiscalYear={selectedFiscalYear} />
      )}
    </div>
  )
}
