import { useCallback, useEffect, useState } from 'react'
import { Download, FileText, Trash2, Upload } from 'lucide-react'
import { attachmentApi, fiscalYearApi } from '@/services/api'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import AttachmentPreviewPanel from '@/components/AttachmentPreviewPanel'
import { AttachmentRole } from '@/types'
import type { EntityAttachment, FiscalYear } from '@/types'
import { getErrorMessage } from '@/utils/errors'
import Chip from './Chip'

const KINDS: { value: AttachmentRole; label: string }[] = [
  { value: AttachmentRole.ANNUAL_REPORT, label: 'Årsredovisning' },
  { value: AttachmentRole.TAX_RETURN, label: 'Inkomstdeklaration' },
  { value: AttachmentRole.YEAR_END_STATEMENT, label: 'Årsbesked eller kontoutdrag' },
  { value: AttachmentRole.MEETING_MINUTES, label: 'Protokoll' },
  { value: AttachmentRole.SUPPORTING, label: 'Övrigt' },
]

const kindLabel = (role: AttachmentRole) => KINDS.find((k) => k.value === role)?.label ?? 'Övrigt'

const MAX_MB = 30

// The server's times are UTC without a time zone
const savedOn = (createdAt: string) =>
  new Date(createdAt + (createdAt.endsWith('Z') ? '' : 'Z')).toLocaleDateString('sv-SE')

// Render with key={fiscalYear.id}, so that nothing from the previous year is left on screen.
export default function FiscalYearDocuments({ fiscalYear }: { fiscalYear: FiscalYear }) {
  const { user } = useAuth()
  const { showToast } = useToast()
  const [documents, setDocuments] = useState<EntityAttachment[] | null>(null)
  const [failed, setFailed] = useState(false)
  // Nothing is preselected: on a closed year only an administrator can remove a document saved as the wrong type
  const [kind, setKind] = useState<AttachmentRole | ''>('')
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState<EntityAttachment | null>(null)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [minimized, setMinimized] = useState(false)

  const canRemove = !fiscalYear.is_closed || !!user?.is_admin

  const load = useCallback(async () => {
    try {
      setDocuments((await fiscalYearApi.documents(fiscalYear.id)).data)
      setFailed(false)
    } catch {
      setFailed(true)
    }
  }, [fiscalYear.id])

  useEffect(() => {
    load()
  }, [load])

  // Fetch the file for the open preview, and release it when the preview changes or closes
  useEffect(() => {
    if (!preview) return
    let cancelled = false
    let url: string | null = null
    attachmentApi
      .download(preview.attachment_id)
      .then((r) => {
        if (cancelled) return
        url = window.URL.createObjectURL(new Blob([r.data], { type: preview.mime_type }))
        setPreviewUrl(url)
      })
      .catch(() => {
        if (cancelled) return
        showToast('Kunde inte öppna dokumentet', 'error')
        setPreview(null)
      })
    return () => {
      cancelled = true
      if (url) window.URL.revokeObjectURL(url)
      setPreviewUrl(null)
    }
  }, [preview, showToast])

  const upload = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (!kind) return
    setBusy(true)
    let saved = 0
    for (const file of files) {
      if (file.size > MAX_MB * 1024 * 1024) {
        showToast(`${file.name} är för stor. Högst ${MAX_MB} MB.`, 'error')
        continue
      }
      try {
        await fiscalYearApi.addDocument(fiscalYear.id, kind, file)
        saved += 1
      } catch (err) {
        showToast(`${file.name}: ${getErrorMessage(err, 'kunde inte sparas')}`, 'error')
      }
    }
    if (saved) showToast(saved === 1 ? 'Dokumentet är sparat' : `${saved} dokument är sparade`, 'success')
    await load()
    setBusy(false)
  }

  const download = async (doc: EntityAttachment) => {
    try {
      const r = await attachmentApi.download(doc.attachment_id)
      const url = window.URL.createObjectURL(new Blob([r.data], { type: doc.mime_type }))
      const a = document.createElement('a')
      a.href = url
      a.download = doc.original_filename
      a.click()
      window.URL.revokeObjectURL(url)
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte ladda ner dokumentet'), 'error')
    }
  }

  const remove = async (doc: EntityAttachment) => {
    if (
      !confirm(
        `Ta bort ${doc.original_filename} från ${fiscalYear.label}? ` +
          'Filen ligger kvar bland olänkade bilagor under Företagsinställningar.'
      )
    ) {
      return
    }
    try {
      await fiscalYearApi.removeDocument(fiscalYear.id, doc.attachment_id)
      if (preview?.link_id === doc.link_id) setPreview(null)
      await load()
    } catch (err) {
      showToast(getErrorMessage(err, 'Kunde inte ta bort dokumentet'), 'error')
    }
  }

  return (
    <section className="card space-y-4" aria-labelledby="year-documents-title">
      <div>
        <h2 id="year-documents-title" className="text-lg font-semibold text-gray-900">
          Dokument för {fiscalYear.label}
        </h2>
        <p className="text-sm text-gray-600">
          Spara den undertecknade årsredovisningen, deklarationen, årsbesked och protokoll här. Det går även när året är
          stängt.
        </p>
      </div>

      {failed ? (
        <p className="text-sm text-red-700">
          Dokumenten kunde inte läsas.{' '}
          <button type="button" className="font-medium underline" onClick={load}>
            Försök igen
          </button>
        </p>
      ) : documents === null ? (
        <p className="text-sm text-gray-500">Laddar…</p>
      ) : documents.length === 0 ? (
        <p className="text-sm text-gray-500">Inga dokument sparade för året.</p>
      ) : (
        <ul className="divide-y divide-gray-100">
          {documents.map((doc) => (
            <li key={doc.link_id} className="flex flex-wrap items-center gap-3 py-2">
              <FileText className="h-5 w-5 flex-shrink-0 text-gray-400" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <button
                  type="button"
                  className="block max-w-full truncate text-left text-sm font-medium text-primary-700 hover:underline"
                  onClick={() => {
                    setMinimized(false)
                    setPreview(doc)
                  }}
                >
                  {doc.original_filename}
                </button>
                <span className="text-xs text-gray-500">Sparat {savedOn(doc.created_at)}</span>
              </div>
              <Chip>{kindLabel(doc.role)}</Chip>
              <button
                type="button"
                className="p-2 text-gray-600 hover:text-gray-900"
                aria-label={`Ladda ner ${doc.original_filename}`}
                title="Ladda ner"
                onClick={() => download(doc)}
              >
                <Download className="h-4 w-4" />
              </button>
              {canRemove && (
                <button
                  type="button"
                  className="p-2 text-red-600 hover:text-red-800"
                  aria-label={`Ta bort ${doc.original_filename}`}
                  title="Ta bort"
                  onClick={() => remove(doc)}
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm font-medium text-gray-700">
          Typ av dokument
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as AttachmentRole)}
            className="mt-1 block rounded-md border border-gray-300 px-3 py-2"
          >
            <option value="" disabled>
              Välj typ
            </option>
            {KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
        </label>
        <label
          className={`btn btn-secondary inline-flex cursor-pointer items-center focus-within:ring-2 focus-within:ring-primary-500 ${busy || !kind ? 'opacity-50' : ''}`}
        >
          <Upload className="mr-2 h-4 w-4" aria-hidden="true" />
          {busy ? 'Sparar…' : 'Ladda upp'}
          <input
            type="file"
            className="sr-only"
            accept=".pdf,.jpg,.jpeg,.png,.gif"
            multiple
            disabled={busy || !kind}
            onChange={upload}
          />
        </label>
        <p className="pb-2 text-xs text-gray-500">PDF, JPG, PNG eller GIF, högst {MAX_MB} MB per fil</p>
      </div>

      {preview && (
        <AttachmentPreviewPanel
          attachment={preview}
          previewUrl={previewUrl}
          previewLoading={!previewUrl}
          isMinimized={minimized}
          onMinimize={() => setMinimized(!minimized)}
          onClose={() => setPreview(null)}
          onDownload={() => download(preview)}
        />
      )}
    </section>
  )
}
