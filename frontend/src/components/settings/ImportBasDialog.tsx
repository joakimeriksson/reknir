import { useCallback, useState } from 'react'
import { BookOpen } from 'lucide-react'
import SimpleDialog from '@/components/SimpleDialog'
import { useToast } from '@/contexts/ToastContext'
import type { FiscalYear } from '@/types'
import { importBasChart } from '@/utils/basChart'
import { getErrorMessage } from '@/utils/errors'

interface Props {
  fiscalYear: FiscalYear
  onClose: () => void
  onImported: () => void
}

/** Asks whether a new fiscal year, with no earlier year to copy from, should start with the BAS accounts. */
export default function ImportBasDialog({ fiscalYear, onClose, onImported }: Props) {
  const { showToast } = useToast()
  const [importing, setImporting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const close = useCallback(() => {
    if (!importing) onClose()
  }, [importing, onClose])

  const handleImport = async () => {
    setImporting(true)
    setError(null)
    try {
      const count = await importBasChart(fiscalYear.company_id, fiscalYear.id)
      showToast(`${count} konton är inlagda i ${fiscalYear.label}`, 'success')
      onImported()
    } catch (err) {
      console.error('Failed to import the BAS accounts:', err)
      setError(getErrorMessage(err, 'Kunde inte lägga in kontoplanen. Försök igen om en stund.'))
      setImporting(false)
    }
  }

  return (
    <SimpleDialog
      title="Vill du lägga in BAS-kontoplanen?"
      tone="info"
      icon={BookOpen}
      onClose={close}
      footer={
        <>
          <button type="button" onClick={close} disabled={importing} className="btn btn-secondary">
            Nej, inte nu
          </button>
          <button type="button" onClick={handleImport} disabled={importing} className="btn btn-primary">
            {importing ? 'Lägger in...' : 'Ja, lägg in den'}
          </button>
        </>
      }
    >
      <div className="space-y-3 text-gray-700">
        <p>Räkenskapsåret {fiscalYear.label} är skapat, men det har inga konton. Om du svarar ja får du:</p>
        <ul className="list-disc space-y-1 pl-5">
          <li>de vanligaste kontona i BAS 2024</li>
          <li>standardkonton för fakturor och moms</li>
          <li>konteringsmallar</li>
        </ul>
        <p>Svarar du nej kan du lägga in den senare på sidan Kontoplan.</p>
        {error && <p className="text-sm text-red-700">{error}</p>}
      </div>
    </SimpleDialog>
  )
}
