import { ReactNode, useEffect, useId, useRef } from 'react'
import { createPortal } from 'react-dom'
import { X, type LucideIcon } from 'lucide-react'

interface SimpleDialogProps {
  title: string
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  widthClass?: string
  /** Coloured header: 'danger' (red) before something is removed for good, 'info' (blue) for other messages */
  tone?: 'danger' | 'info'
  /** Shown in the coloured header */
  icon?: LucideIcon
}

const TONES = {
  danger: 'from-red-500 to-red-600',
  info: 'from-primary-600 to-primary-700',
}

/** A small modal dialog: backdrop, title, close on Escape, focus kept inside while open. */
export default function SimpleDialog({
  title,
  onClose,
  children,
  footer,
  widthClass = 'max-w-lg',
  tone,
  icon: Icon,
}: SimpleDialogProps) {
  const titleId = useId()
  const panelRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null
    const first = panelRef.current?.querySelector<HTMLElement>(
      'input, select, textarea, button:not([data-dialog-close])'
    )
    first?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      previouslyFocused?.focus()
    }
  }, [onClose])

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onMouseDown={onClose}>
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className={`w-full ${widthClass} max-h-[90vh] overflow-y-auto rounded-lg bg-white shadow-xl`}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div
          className={`flex justify-between gap-4 px-6 py-4 ${
            tone ? `items-center bg-gradient-to-r ${TONES[tone]}` : 'items-start border-b border-gray-200'
          }`}
        >
          <div className="flex items-center gap-3">
            {tone && Icon && (
              <div className="rounded-full bg-white bg-opacity-20 p-2">
                <Icon className="h-6 w-6 text-white" />
              </div>
            )}
            <h2 id={titleId} className={tone ? 'text-xl font-semibold text-white' : 'text-lg font-semibold text-gray-900'}>
              {title}
            </h2>
          </div>
          <button
            type="button"
            data-dialog-close
            onClick={onClose}
            className={`rounded-md p-1 ${
              tone ? 'text-white hover:bg-white/20' : 'text-gray-500 hover:bg-gray-100 hover:text-gray-700'
            }`}
            aria-label="Stäng"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="px-6 py-4">{children}</div>
        {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-gray-200 px-6 py-4">{footer}</div>}
      </div>
    </div>,
    document.body
  )
}
