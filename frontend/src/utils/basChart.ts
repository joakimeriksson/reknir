import { companyApi, postingTemplateApi } from '@/services/api'

/**
 * Gives an empty fiscal year what the setup guide starts a company with: the BAS accounts, the default accounts and the
 * posting templates. What the company already has of the last two is kept. Returns the number of accounts.
 */
export async function importBasChart(companyId: number, fiscalYearId: number): Promise<number> {
  const response = await companyApi.seedBas(companyId, fiscalYearId)
  try {
    const templates = await postingTemplateApi.list(companyId)
    if (templates.data.length === 0) await companyApi.seedTemplates(companyId)
  } catch (error) {
    console.warn('Failed to seed posting templates, but continuing...', error) // the accounts are there
  }
  return response.data.accounts_created
}
