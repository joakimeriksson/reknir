import { useState } from 'react'
import { FileText, Lock, Trash2 } from 'lucide-react'
import SimpleDialog from '@/components/SimpleDialog'
import type { EntityAttachment } from '@/types'
import { getErrorMessage } from '@/utils/errors'

interface RemoveAttachmentDialogProps {
  attachment: EntityAttachment
  title: string
  onRemove: () => Promise<void>
  onClose: () => void
}

/** Asks before a file is removed, or says why it cannot be: the period is locked, or it is our own invoice. */
export default function RemoveAttachmentDialog({ attachment, title, onRemove, onClose }: RemoveAttachmentDialogProps) {
  const [refused, setRefused] = useState(attachment.removal_refused)
  const [removing, setRemoving] = useState(false)

  const remove = async () => {
    setRemoving(true)
    try {
      await onRemove()
    } catch (error) {
      setRefused(getErrorMessage(error, 'Något gick fel. Försök igen om en stund.'))
      setRemoving(false)
      return
    }
    onClose()
  }

  return (
    <SimpleDialog
      title={refused ? 'Filen kan inte tas bort' : title}
      tone={refused ? 'info' : 'danger'}
      icon={refused ? Lock : Trash2}
      widthClass="max-w-md"
      onClose={onClose}
      footer={
        refused ? (
          <button type="button" onClick={onClose} className="btn btn-primary">
            Stäng
          </button>
        ) : (
          <>
            <button type="button" onClick={onClose} disabled={removing} className="btn btn-secondary">
              Avbryt
            </button>
            <button
              type="button"
              onClick={remove}
              disabled={removing}
              className="btn btn-danger inline-flex items-center gap-2"
            >
              <Trash2 className="h-4 w-4" />
              {removing ? 'Tar bort…' : 'Ta bort'}
            </button>
          </>
        )
      }
    >
      <div className="space-y-3 text-gray-700">
        {!refused && <p>Är du säker på att du vill ta bort följande fil?</p>}
        <div className="flex items-center gap-3 rounded-lg border border-gray-200 bg-gray-50 p-4">
          <FileText className="h-5 w-5 flex-shrink-0 text-gray-400" />
          <p className="min-w-0 break-words font-semibold text-gray-900">{attachment.original_filename}</p>
        </div>
        {refused && <p>{refused}</p>}
      </div>
    </SimpleDialog>
  )
}
