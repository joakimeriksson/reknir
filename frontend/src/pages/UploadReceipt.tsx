import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { AlertCircle, Camera, CheckCircle, FileText, Loader2, Receipt } from 'lucide-react'
import { uploadLinkApi } from '@/services/api'
import { ACCEPTED_FILES } from '@/components/proposals/files'
import { getErrorMessage } from '@/utils/errors'

/** Opened with a one-time link from an AI, often on a phone: send one receipt, without logging in. */
export default function UploadReceipt() {
  const { token = '' } = useParams()
  const [link, setLink] = useState<{ company_name: string; expires_at: string } | null>(null)
  const [invalid, setInvalid] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [sent, setSent] = useState<string | null>(null)

  useEffect(() => {
    uploadLinkApi
      .get(token)
      .then((response) => setLink(response.data))
      .catch((err) => setInvalid(getErrorMessage(err, 'Reknir svarar inte. Försök igen om en stund.')))
  }, [token])

  const upload = async (file: File) => {
    setUploading(true)
    setError(null)
    try {
      setSent((await uploadLinkApi.upload(token, file)).data.original_filename)
    } catch (err) {
      setError(getErrorMessage(err, 'Filen kunde inte skickas. Försök igen.'))
    } finally {
      setUploading(false)
    }
  }

  const picker = (label: string, Icon: typeof Camera, style: string, input: { accept: string; capture?: 'environment' }) => (
    <label className={`btn ${style} w-full inline-flex items-center justify-center py-3 cursor-pointer`}>
      <Icon className="w-5 h-5 mr-2" />
      {label}
      <input
        type="file"
        className="hidden"
        {...input}
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) upload(file)
          e.target.value = ''
        }}
      />
    </label>
  )

  const content = () => {
    if (sent) {
      return (
        <>
          <CheckCircle className="w-14 h-14 text-green-600 mx-auto mb-4" />
          <h1 className="text-2xl font-bold mb-2">Klart</h1>
          <p className="text-gray-600 break-words">
            {sent} har kommit fram till Reknir. Gå tillbaka till chatten och säg att filen är uppladdad.
          </p>
        </>
      )
    }
    if (invalid) {
      return (
        <>
          <AlertCircle className="w-14 h-14 text-amber-600 mx-auto mb-4" />
          <h1 className="text-2xl font-bold mb-2">Länken fungerar inte</h1>
          <p className="text-gray-600">{invalid}</p>
        </>
      )
    }
    if (!link) return <p className="text-gray-600">Laddar...</p>
    const until = new Date(link.expires_at + 'Z').toLocaleTimeString('sv-SE', { hour: '2-digit', minute: '2-digit' })
    return (
      <>
        <Receipt className="w-14 h-14 text-primary-600 mx-auto mb-4" />
        <h1 className="text-2xl font-bold mb-2">Skicka ett kvitto</h1>
        <p className="text-gray-600 mb-6">
          Filen sparas hos <span className="font-semibold text-gray-900">{link.company_name}</span> i Reknir. Länken gäller
          för en fil, till klockan {until}.
        </p>
        {error && <p className="mb-4 p-3 bg-red-50 border border-red-200 rounded text-sm text-red-800">{error}</p>}
        {uploading ? (
          <p className="inline-flex items-center text-gray-600">
            <Loader2 className="w-5 h-5 mr-2 animate-spin" />
            Skickar...
          </p>
        ) : (
          <div className="space-y-3">
            {picker('Fota kvittot', Camera, 'btn-primary', { accept: 'image/*', capture: 'environment' })}
            {picker('Välj en fil', FileText, 'btn-secondary', { accept: ACCEPTED_FILES })}
            <p className="text-xs text-gray-500">PDF, JPG, PNG eller GIF, högst 30 MB.</p>
          </div>
        )}
      </>
    )
  }

  return (
    <div className="min-h-screen bg-gray-50 flex items-center justify-center p-4">
      <div className="card max-w-md w-full text-center">{content()}</div>
    </div>
  )
}
