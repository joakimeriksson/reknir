import { useEffect, useState } from 'react'
import { AlertCircle, ChevronLeft, ChevronRight, FileText, Paperclip, Upload } from 'lucide-react'
import { attachmentApi } from '@/services/api'
import { ImageViewer } from '@/components/AttachmentPreviewPanel'
import type { ProposalDocument } from '@/types'
import { ACCEPTED_FILES } from './files'

interface DocumentPanelProps {
  documents: ProposalDocument[]
  caption: string
  /** Set while the proposal waits, so that a missing receipt can be added */
  onUpload?: (files: File[]) => void
  uploading?: boolean
}

function useFileUrl(document: ProposalDocument | undefined): string | null {
  const [url, setUrl] = useState<string | null>(null)
  const id = document?.attachment_id
  const type = document?.mime_type
  useEffect(() => {
    if (id === undefined) return
    let current: string | null = null
    let gone = false
    attachmentApi
      .download(id)
      .then((response) => {
        if (gone) return
        current = URL.createObjectURL(new Blob([response.data], { type }))
        setUrl(current)
      })
      .catch((error) => console.error('Failed to load the document:', error))
    return () => {
      gone = true
      if (current) URL.revokeObjectURL(current)
      setUrl(null)
    }
  }, [id, type])
  return url
}

/** The receipt beside the posting. On a small screen: a row that opens the file. */
export default function DocumentPanel({ documents, caption, onUpload, uploading }: DocumentPanelProps) {
  const [index, setIndex] = useState(0)
  const document = documents[Math.min(index, documents.length - 1)]
  const url = useFileUrl(document)
  const isImage = document?.mime_type.startsWith('image/')

  const upload = onUpload && (
    <label
      className={`btn btn-secondary btn-sm inline-flex items-center flex-shrink-0 ${uploading ? 'opacity-50' : 'cursor-pointer'}`}
    >
      <Upload className="w-3.5 h-3.5 mr-1.5" />
      {uploading ? 'Laddar upp...' : document ? 'Lägg till' : 'Ladda upp'}
      <input
        type="file"
        multiple
        accept={ACCEPTED_FILES}
        disabled={uploading}
        className="hidden"
        onChange={(e) => {
          if (e.target.files?.length) onUpload(Array.from(e.target.files))
          e.target.value = ''
        }}
      />
    </label>
  )

  if (!document) {
    return (
      <div className="card !p-4 flex items-center gap-3">
        <AlertCircle className="w-5 h-5 text-amber-600 flex-shrink-0" />
        <div className="flex-1">
          <p className="text-sm font-medium text-amber-800">Underlag saknas</p>
          <p className="text-sm text-gray-600">
            {onUpload ? 'Bokföringen behöver ett kvitto eller en faktura.' : 'Förslaget har inget kvitto och ingen faktura.'}
          </p>
        </div>
        {upload}
      </div>
    )
  }

  const step = (to: number, label: string, Icon: typeof ChevronLeft) => (
    <button
      type="button"
      onClick={() => setIndex(to)}
      disabled={!documents[to]}
      title={label}
      className="p-1 rounded text-gray-600 hover:bg-gray-100 disabled:text-gray-300"
    >
      <Icon className="w-4 h-4" />
    </button>
  )
  const steps = documents.length > 1 && (
    <span className="flex items-center flex-shrink-0 text-xs text-gray-500">
      {step(index - 1, 'Föregående', ChevronLeft)}
      {index + 1}/{documents.length}
      {step(index + 1, 'Nästa', ChevronRight)}
    </span>
  )

  return (
    <>
      <div className="lg:hidden card !p-3 flex items-center gap-3">
        <a href={url ?? undefined} target="_blank" rel="noreferrer" className="flex items-center gap-3 flex-1 min-w-0">
          <span className="w-12 h-14 rounded border border-gray-200 overflow-hidden flex-shrink-0 bg-white flex items-center justify-center">
            {isImage && url ? (
              <img src={url} alt="" className="w-full h-full object-cover object-top" />
            ) : (
              <FileText className="w-6 h-6 text-gray-400" />
            )}
          </span>
          <span className="flex-1 min-w-0">
            <span className="block text-sm font-medium truncate">{document.original_filename}</span>
            <span className="block text-xs text-gray-500">{caption}</span>
          </span>
        </a>
        {steps}
        {upload || <ChevronRight className="w-5 h-5 text-gray-400" />}
      </div>

      <div className="hidden lg:flex card !p-0 overflow-hidden flex-col h-[calc(100vh-3rem)] max-h-[760px]">
        <div className="px-4 py-3 border-b border-gray-200 flex items-center gap-2">
          <Paperclip className="w-4 h-4 text-gray-500 flex-shrink-0" />
          <span className="flex-1 min-w-0">
            <span className="block text-sm font-medium truncate">{document.original_filename}</span>
            <span className="block text-xs text-gray-500">{caption}</span>
          </span>
          {steps}
          {upload}
        </div>
        <div className="flex-1 bg-gray-100 p-2 overflow-hidden">
          {url &&
            (isImage ? (
              <ImageViewer src={url} alt={document.original_filename} />
            ) : (
              <iframe src={url} title={document.original_filename} className="w-full h-full bg-white rounded" />
            ))}
        </div>
      </div>
    </>
  )
}
