import { ArrowLeft, ArrowRight } from 'lucide-react'

interface StepFooterProps {
  onBack?: () => void
  backLabel?: string
  onNext?: () => void
  nextLabel?: string
  nextDisabled?: boolean
  note?: string
}

export default function StepFooter({
  onBack,
  backLabel = 'Tillbaka',
  onNext,
  nextLabel,
  nextDisabled,
  note = 'Sparas automatiskt. Inget bokförs förrän du slutför.',
}: StepFooterProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      {onBack ? (
        <button type="button" onClick={onBack} className="btn btn-secondary flex min-h-[44px] items-center gap-2">
          <ArrowLeft className="h-4 w-4" />
          {backLabel}
        </button>
      ) : (
        <span />
      )}
      <div className="flex flex-wrap items-center gap-3">
        {note && <span className="text-sm text-gray-600">{note}</span>}
        {onNext && nextLabel && (
          <button
            type="button"
            onClick={onNext}
            disabled={nextDisabled}
            className="btn btn-primary flex min-h-[44px] items-center gap-2 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {nextLabel}
            <ArrowRight className="h-4 w-4" />
          </button>
        )}
      </div>
    </div>
  )
}
