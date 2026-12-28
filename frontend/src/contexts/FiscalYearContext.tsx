import { createContext, useContext, useState, useEffect, useCallback, ReactNode } from 'react'
import { fiscalYearApi } from '@/services/api'
import type { FiscalYear } from '@/types'
import { useCompany } from './CompanyContext'

interface FiscalYearContextType {
  fiscalYears: FiscalYear[]
  selectedFiscalYear: FiscalYear | null
  setSelectedFiscalYear: (fiscalYear: FiscalYear | null) => void
  loadFiscalYears: (companyId: number) => Promise<void>
  loading: boolean
}

const FiscalYearContext = createContext<FiscalYearContextType | undefined>(undefined)

export function FiscalYearProvider({ children }: { children: ReactNode }) {
  const { selectedCompany } = useCompany()
  const [fiscalYears, setFiscalYears] = useState<FiscalYear[]>([])
  const [selectedFiscalYear, setSelectedFiscalYear] = useState<FiscalYear | null>(null)
  const [loading, setLoading] = useState(false)

  const loadFiscalYears = useCallback(async (companyId: number) => {
    try {
      setLoading(true)
      const response = await fiscalYearApi.list(companyId)
      const years = response.data
      setFiscalYears(years)

      // Preserve user's selection if it's still valid, otherwise auto-select
      if (years.length > 0) {
        setSelectedFiscalYear((prev) => {
          // If user has a selection and it's still in the list, keep it. The new copy is
          // used only when something changed (e.g. the year was closed or reopened), so
          // that pages do not reload for nothing.
          const same = prev && years.find((fy) => fy.id === prev.id)
          if (same) {
            return JSON.stringify(same) === JSON.stringify(prev) ? prev : same
          }
          // Otherwise, select current fiscal year or most recent one
          const current = years.find((fy) => fy.is_current)
          return current || years[0]
        })
      } else {
        setSelectedFiscalYear(null)
      }
    } catch (error) {
      console.error('Failed to load fiscal years:', error)
    } finally {
      setLoading(false)
    }
  }, [])

  // Auto-load fiscal years when selected company changes
  useEffect(() => {
    if (selectedCompany) {
      loadFiscalYears(selectedCompany.id)
    } else {
      setFiscalYears([])
      setSelectedFiscalYear(null)
    }
  }, [selectedCompany])

  return (
    <FiscalYearContext.Provider
      value={{
        fiscalYears,
        selectedFiscalYear,
        setSelectedFiscalYear,
        loadFiscalYears,
        loading,
      }}
    >
      {children}
    </FiscalYearContext.Provider>
  )
}

export function useFiscalYear() {
  const context = useContext(FiscalYearContext)
  if (context === undefined) {
    throw new Error('useFiscalYear must be used within a FiscalYearProvider')
  }
  return context
}
