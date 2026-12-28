import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AlertCircle, CheckCircle, ChevronRight, FileText, Inbox, Trash2, Upload } from 'lucide-react'
import { attachmentApi, proposalApi } from '@/services/api'
import type { Attachment, ProposalListItem, ProposalStatus } from '@/types'
import { ACCEPTED_FILES, uploadFiles } from '@/components/proposals/files'
import { useCompany } from '@/contexts/CompanyContext'
import { useToast } from '@/contexts/ToastContext'
import { getErrorMessage } from '@/utils/errors'
import { formatAmountOre } from '@/utils/format'

type Tab = 'pending' | 'approved' | 'closed'

const TABS: { key: Tab; label: string; statuses: ProposalStatus[]; empty: string }[] = [
  { key: 'pending', label: 'Väntar', statuses: ['pending'], empty: 'Inga förslag väntar på dig.' },
  { key: 'approved', label: 'Godkända', statuses: ['approved'], empty: 'Inga förslag har godkänts än.' },
  { key: 'closed', label: 'Avslagna', statuses: ['rejected', 'withdrawn'], empty: 'Inga förslag har avslagits.' },
]

const FIRST_DOCUMENTS = 10

function outcome(item: ProposalListItem): string | null {
  if (item.status === 'approved') return item.verifications.length ? `Bokfört som ${item.verifications.join(', ')}` : null
  const note = item.decision_note ? `: ${item.decision_note}` : ''
  if (item.status === 'rejected') return `Avslaget${note}`
  if (item.status === 'withdrawn') return `Tillbakadraget av AI:n${note}`
  return null
}

/** What an AI has suggested, and receipts that nobody has booked yet. */
export default function Proposals() {
  const navigate = useNavigate()
  const { showToast } = useToast()
  const { selectedCompany } = useCompany()
  const companyId = selectedCompany?.id
  const [tab, setTab] = useState<Tab>('pending')
  const [items, setItems] = useState<ProposalListItem[] | null>(null)
  const [counts, setCounts] = useState<Record<ProposalStatus, number> | null>(null)
  const [documents, setDocuments] = useState<Attachment[]>([])
  const [showAll, setShowAll] = useState(false)
  const [uploading, setUploading] = useState(false)

  const load = useCallback(async () => {
    if (!companyId) return
    const statuses = TABS.find((t) => t.key === tab)!.statuses
    try {
      const [files, ...lists] = await Promise.all([
        attachmentApi.list(companyId),
        ...statuses.map((status) => proposalApi.list(companyId, status)),
      ])
      setItems(lists.flatMap((list) => list.data.items).sort((a, b) => b.id - a.id))
      setCounts(lists[0].data.counts)
      setDocuments(files.data.filter((f) => !f.links?.length && !f.proposal_id).sort((a, b) => b.id - a.id))
    } catch (err) {
      setItems([])
      showToast(getErrorMessage(err, 'Kunde inte hämta förslagen'), 'error')
    }
  }, [companyId, tab, showToast])

  useEffect(() => {
    setItems(null)
    load()
    // An AI may have added some while the page was in the background
    window.addEventListener('focus', load)
    return () => window.removeEventListener('focus', load)
  }, [load])

  const upload = async (files: File[]) => {
    if (!companyId) return
    setUploading(true)
    const { ids, errors } = await uploadFiles(companyId, files)
    setUploading(false)
    errors.forEach((error) => showToast(error, 'error'))
    if (ids.length) showToast(ids.length === 1 ? 'Underlaget är uppladdat' : `${ids.length} underlag är uppladdade`)
    load()
  }

  const remove = async (file: Attachment) => {
    if (!confirm(`Ta bort ${file.original_filename}? Filen raderas från Reknir.`)) return
    try {
      await attachmentApi.delete(file.id)
      load()
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte ta bort filen'), 'error')
    }
  }

  if (!selectedCompany) {
    return <div className="text-center py-12 text-gray-600">Välj ett företag för att se förslagen.</div>
  }

  const count = (statuses: ProposalStatus[]) =>
    counts ? ` (${statuses.reduce((sum, status) => sum + counts[status], 0)})` : ''
  const visibleDocuments = showAll ? documents : documents.slice(0, FIRST_DOCUMENTS)

  return (
    <div>
      <div className="flex flex-wrap justify-between items-start gap-4 mb-6">
        <div>
          <h1 className="text-3xl font-bold">Förslag</h1>
          <p className="text-gray-600 mt-1">
            Här hamnar det som en AI, till exempel Claude, föreslår. Inget bokförs förrän du godkänner det.
          </p>
        </div>
        <label className={`btn btn-primary inline-flex items-center ${uploading ? 'opacity-50' : 'cursor-pointer'}`}>
          <Upload className="w-4 h-4 mr-2" />
          {uploading ? 'Laddar upp...' : 'Ladda upp underlag'}
          <input
            type="file"
            multiple
            accept={ACCEPTED_FILES}
            disabled={uploading}
            className="hidden"
            onChange={(e) => {
              if (e.target.files?.length) upload(Array.from(e.target.files))
              e.target.value = ''
            }}
          />
        </label>
      </div>

      <div className="border-b border-gray-200 mb-6">
        <nav className="-mb-px flex space-x-8">
          {TABS.map(({ key, label, statuses }) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`py-4 px-1 border-b-2 font-medium text-sm ${
                tab === key
                  ? 'border-primary-500 text-primary-600'
                  : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
            >
              {label}
              {count(statuses)}
            </button>
          ))}
        </nav>
      </div>

      <div className="card !p-0 overflow-hidden mb-6">
        {items === null ? (
          <p className="p-8 text-center text-gray-500">Laddar...</p>
        ) : items.length === 0 ? (
          <div className="p-8 text-center text-gray-500">
            <Inbox className="w-12 h-12 mx-auto mb-2 text-gray-300" />
            <p>{TABS.find((t) => t.key === tab)!.empty}</p>
          </div>
        ) : (
          <table className="min-w-full divide-y divide-gray-200">
            <thead>
              <tr className="text-xs font-medium text-gray-500 uppercase">
                <th className="hidden md:table-cell px-6 py-3 text-left">Nr</th>
                <th className="px-4 py-3 text-left">Förslag</th>
                <th className="hidden md:table-cell px-4 py-3 text-left">Datum</th>
                <th className="px-4 py-3 text-right">Belopp</th>
                <th className="hidden md:table-cell px-4 py-3 text-left">Underlag</th>
                <th className="hidden md:table-cell px-4 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {items.map((item) => (
                <tr
                  key={item.id}
                  className="hover:bg-gray-50 cursor-pointer"
                  onClick={() => navigate(`/proposals/${item.id}`)}
                >
                  <td className="hidden md:table-cell px-6 py-4 text-sm text-gray-500">#{item.id}</td>
                  <td className="px-4 py-4">
                    <p className="text-sm font-medium">{item.title}</p>
                    <p className="text-sm text-gray-500">{outcome(item) ?? item.summary}</p>
                    <p className="md:hidden text-sm text-gray-500">
                      {item.transaction_date}
                      {!item.has_document && item.needs_document && (
                        <span className="text-amber-700">, underlag saknas</span>
                      )}
                    </p>
                  </td>
                  <td className="hidden md:table-cell px-4 py-4 text-sm whitespace-nowrap">{item.transaction_date}</td>
                  <td className="px-4 py-4 text-sm text-right font-mono whitespace-nowrap align-top md:align-middle">
                    {formatAmountOre(item.amount)} kr
                  </td>
                  <td className="hidden md:table-cell px-4 py-4 text-sm whitespace-nowrap">
                    {item.has_document ? (
                      <span className="inline-flex items-center text-green-700">
                        <CheckCircle className="w-4 h-4 mr-1.5" />
                        Finns
                      </span>
                    ) : item.needs_document ? (
                      <span className="inline-flex items-center text-amber-700">
                        <AlertCircle className="w-4 h-4 mr-1.5" />
                        Saknas
                      </span>
                    ) : (
                      <span className="text-gray-500">Behövs inte</span>
                    )}
                  </td>
                  <td className="hidden md:table-cell px-4 py-4 text-right">
                    <ChevronRight className="w-5 h-5 text-gray-400 inline" />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {documents.length > 0 && (
        <div className="card">
          <h2 className="text-xl font-bold">Underlag som väntar på bokföring</h2>
          <p className="text-sm text-gray-600 mt-1 mb-4">Be Claude bokföra dem, eller bokför själv.</p>
          <div className="space-y-2">
            {visibleDocuments.map((file) => (
              <div key={file.id} className="flex items-center gap-3 p-3 bg-gray-50 rounded-lg">
                <FileText className="w-6 h-6 text-gray-400 flex-shrink-0" />
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium truncate">{file.original_filename}</p>
                  <p className="text-xs text-gray-500">
                    {Math.max(1, Math.round(file.size_bytes / 1024))} KB, uppladdad{' '}
                    {new Date(file.created_at + 'Z').toLocaleDateString('sv-SE', { day: 'numeric', month: 'short' })}
                  </p>
                </div>
                <button
                  onClick={() => navigate('/verifications', { state: { attachmentIds: [file.id] } })}
                  className="text-sm font-medium text-primary-600 hover:text-primary-800 whitespace-nowrap"
                >
                  Bokför själv
                </button>
                <button
                  onClick={() => remove(file)}
                  title="Ta bort filen"
                  className="p-2 text-gray-400 hover:text-red-700"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>
          {documents.length > FIRST_DOCUMENTS && (
            <button
              onClick={() => setShowAll(!showAll)}
              className="mt-3 text-sm font-medium text-primary-600 hover:text-primary-800"
            >
              {showAll ? 'Visa färre' : `Visa alla ${documents.length}`}
            </button>
          )}
        </div>
      )}
    </div>
  )
}
