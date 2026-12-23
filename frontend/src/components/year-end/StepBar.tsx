import { Check } from 'lucide-react'
import type { ClosingStep } from '@/types'

interface StepBarProps {
  steps: ClosingStep[]
  current: number
  /** Highest step the user may jump to (steps after it are not ready). */
  reachable: number
  onSelect: (step: number) => void
}

export default function StepBar({ steps, current, reachable, onSelect }: StepBarProps) {
  return (
    <nav aria-label="Bokslutets steg" className="rounded-lg bg-white px-5 py-4 shadow">
      <ol className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {steps.map((step, i) => {
          const done = step.number < current
          const active = step.number === current
          const enabled = step.number <= reachable
          const last = i === steps.length - 1
          return (
            <li key={step.key} className={`flex items-center gap-3 ${last ? 'flex-none' : 'flex-auto'}`}>
              <button
                type="button"
                onClick={() => enabled && onSelect(step.number)}
                disabled={!enabled}
                aria-current={active ? 'step' : undefined}
                className={`flex min-h-[44px] items-center gap-2.5 whitespace-nowrap text-sm ${
                  active ? 'font-semibold text-primary-700' : done ? 'font-medium text-gray-900' : 'font-medium text-gray-600'
                } ${enabled ? 'cursor-pointer' : 'cursor-default'}`}
              >
                <span
                  className={`flex h-7 w-7 flex-none items-center justify-center rounded-full border-2 text-[13px] font-semibold ${
                    done
                      ? 'border-primary-700 bg-primary-700 text-white'
                      : active
                        ? 'border-primary-700 bg-white text-primary-700'
                        : 'border-gray-300 bg-white text-gray-600'
                  }`}
                >
                  {done ? <Check className="h-4 w-4" strokeWidth={3} aria-label="Klart" /> : step.number}
                </span>
                <span>{step.label}</span>
              </button>
              {!last && (
                <span
                  aria-hidden="true"
                  className={`h-0.5 min-w-[16px] flex-auto rounded ${done ? 'bg-primary-700' : 'bg-gray-200'}`}
                />
              )}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
