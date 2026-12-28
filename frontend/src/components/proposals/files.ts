import { attachmentApi } from '@/services/api'
import { getErrorMessage } from '@/utils/errors'

/** What Reknir accepts as a receipt or invoice */
export const ACCEPTED_FILES = '.pdf,.jpg,.jpeg,.png,.gif'
const MAX_MB = 30

/** Upload receipts to a company. Those that fail are reported by name, the others are kept. */
export async function uploadFiles(companyId: number, files: File[]): Promise<{ ids: number[]; errors: string[] }> {
  const ids: number[] = []
  const errors: string[] = []
  for (const file of files) {
    if (file.size > MAX_MB * 1024 * 1024) {
      errors.push(`${file.name} är för stor. Högst ${MAX_MB} MB.`)
      continue
    }
    try {
      ids.push((await attachmentApi.upload(companyId, file)).data.id)
    } catch (err) {
      errors.push(`${file.name}: ${getErrorMessage(err, 'kunde inte laddas upp')}`)
    }
  }
  return { ids, errors }
}
