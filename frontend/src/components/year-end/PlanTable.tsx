import type { PlanEntry } from '@/types'
import { formatAmount } from '@/utils/format'

/** Verifications with their lines: one row per line, the verification's number and text on its first row. */
export default function PlanTable({ entries, caption }: { entries: PlanEntry[]; caption: string }) {
  const total = entries.reduce((sum, e) => sum + e.amount, 0)
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-600">
          <tr>
            <th scope="col" className="px-3 py-2">Ver.</th>
            <th scope="col" className="px-3 py-2">Text</th>
            <th scope="col" className="px-3 py-2">Konto</th>
            <th scope="col" className="px-3 py-2 text-right">Debet</th>
            <th scope="col" className="px-3 py-2 text-right">Kredit</th>
          </tr>
        </thead>
        {entries.map((entry) => (
          <tbody key={entry.label} className="border-t border-gray-200">
            {entry.lines.map((line, i) => (
              <tr key={i}>
                {i === 0 ? (
                  <>
                    <th scope="row" rowSpan={entry.lines.length} className="px-3 py-2 text-left align-top font-mono font-semibold">
                      {entry.label}
                    </th>
                    <td rowSpan={entry.lines.length} className="px-3 py-2 align-top text-gray-900">
                      {entry.description}
                    </td>
                  </>
                ) : null}
                <td className="px-3 py-1.5 text-gray-700">
                  <span className="font-mono">{line.account_number}</span> {line.account_name}
                </td>
                <td className="px-3 py-1.5 text-right font-mono">{line.debit ? formatAmount(line.debit) : ''}</td>
                <td className="px-3 py-1.5 text-right font-mono">{line.credit ? formatAmount(line.credit) : ''}</td>
              </tr>
            ))}
          </tbody>
        ))}
        <tfoot className="border-t-2 border-gray-300 font-semibold">
          <tr>
            <th scope="row" colSpan={3} className="px-3 py-2 text-left">
              Summa
            </th>
            <td className="px-3 py-2 text-right font-mono">{formatAmount(total)}</td>
            <td className="px-3 py-2 text-right font-mono">{formatAmount(total)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  )
}
