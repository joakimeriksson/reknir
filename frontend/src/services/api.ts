import axios from 'axios'
import type {
  AdjustmentInput,
  ClosingAdjustments,
  ClosingChecklistItem,
  ClosingChecks,
  ClosingOverview,
  ClosingPlan,
  ClosingSummary,
  ClosingTax,
  ClosingUpdateInput,
  CutoffCandidate,
  Declaration,
  PlanEntry,
  YearClosingStatus,
  Company,
  ConnectionLevel,
  ConnectionRequest,
  SignInSettings,
  FiscalYear,
  FixedAssetDetail,
  FixedAssetDisposeInput,
  FixedAssetInput,
  FixedAssetRegister,
  PurchaseCandidate,
  Account,
  Verification,
  VerificationListItem,
  PostingTemplate,
  TemplateExecutionRequest,
  TemplateExecutionResult,
  BalanceSheet,
  IncomeStatement,
  GeneralLedger,
  Customer,
  Supplier,
  Invoice,
  InvoiceListItem,
  InvoiceCreateData,
  SupplierInvoice,
  SupplierInvoiceListItem,
  SupplierInvoiceCreateData,
  DefaultAccount,
  SIE4PreviewResponse,
  SIE4ImportResponse,
  VATReport,
  VATPeriodsResponse,
  Expense,
  ExpenseCreateData,
  MonthlyStatistics,
  Attachment,
  EntityAttachment,
  AttachmentRole,
  BackupInfo,
  RestoreResponse,
  BackupScheduleResponse,
  BackupScheduleUpdate,
  AISettings,
  AISettingsUpdate,
  OllamaModel,
  OllamaHealth,
  ChatSession,
  ChatSessionDetail,
  AIUpload,
  CompanyImportResponse,
  VerificationGap,
  PeriodLockStatus,
  PeriodLockEntry,
  Deadline,
  AuditLogEntry,
  AgingReport,
  CashFlowReport,
  Proposal,
  ProposalList,
  ProposalStatus,
} from '@/types'
import { rememberPage } from '@/utils/returnTo'

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api'

const api = axios.create({
  baseURL: API_BASE_URL,
})

// Add auth token to all requests
api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('auth_token')
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    return config
  },
  (error) => {
    return Promise.reject(error)
  }
)

// Pages that work without logging in. An old token in the browser must not take the visitor away from them.
const PUBLIC_PAGE = /^\/(login|setup|invite|reset-password|upload)(\/|$)/

// Handle 401 unauthorized responses
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      // Token is invalid or expired, clear it
      localStorage.removeItem('auth_token')
      if (!PUBLIC_PAGE.test(window.location.pathname)) {
        rememberPage()
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  }
)

// Companies
export const companyApi = {
  list: () => api.get<Company[]>('/companies/'),
  get: (id: number) => api.get<Company>(`/companies/${id}`),
  create: (data: Omit<Company, 'id'>) => api.post<Company>('/companies/', data),
  update: (id: number, data: Partial<Company>) => api.patch<Company>(`/companies/${id}`, data),
  delete: (id: number) => api.delete(`/companies/${id}`),
  periodLocks: (id: number) => api.get<PeriodLockStatus>(`/companies/${id}/period-locks`),
  deadlines: (id: number) => api.get<Deadline[]>(`/companies/${id}/deadlines`),
  lockPeriod: (id: number, data: { locked_through: string; note?: string }) =>
    api.post<PeriodLockEntry>(`/companies/${id}/period-locks`, data),
  movePeriodLockBack: (id: number, data: { locked_through: string; reason: string }) =>
    api.post<PeriodLockEntry>(`/companies/${id}/period-locks/move-back`, data),
  initializeDefaults: (id: number, fiscalYearId?: number) =>
    api.post<{ message: string; default_accounts_configured: number }>(
      `/companies/${id}/initialize-defaults`,
      null,
      fiscalYearId ? { params: { fiscal_year_id: fiscalYearId } } : undefined
    ),
  getBasAccounts: () => api.get<{ version: string; description: string; accounts: unknown[] }>('/companies/bas-accounts'),
  seedBas: (id: number, fiscalYearId: number) =>
    api.post(`/companies/${id}/seed-bas`, null, { params: { fiscal_year_id: fiscalYearId } }),
  seedTemplates: (id: number) => api.post(`/companies/${id}/seed-templates`),
  uploadLogo: (id: number, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post<Company>(`/companies/${id}/logo`, formData)
  },
  getLogo: (id: number) => api.get(`/companies/${id}/logo`, { responseType: 'blob' }),
  deleteLogo: (id: number) => api.delete<Company>(`/companies/${id}/logo`),
}

// Fixed asset register (anläggningsregister)
export const fixedAssetApi = {
  register: (companyId: number, fiscalYearId: number) =>
    api.get<FixedAssetRegister>('/fixed-assets/', { params: { company_id: companyId, fiscal_year_id: fiscalYearId } }),
  get: (id: number) => api.get<FixedAssetDetail>(`/fixed-assets/${id}`),
  create: (data: FixedAssetInput) => api.post<FixedAssetDetail>('/fixed-assets/', data),
  update: (id: number, data: Partial<FixedAssetInput>) => api.patch<FixedAssetDetail>(`/fixed-assets/${id}`, data),
  delete: (id: number) => api.delete(`/fixed-assets/${id}`),
  dispose: (id: number, data: FixedAssetDisposeInput) =>
    api.post<FixedAssetDetail>(`/fixed-assets/${id}/dispose`, data),
  purchaseCandidates: (companyId: number, fiscalYearId: number) =>
    api.get<PurchaseCandidate[]>('/fixed-assets/purchase-candidates', {
      params: { company_id: companyId, fiscal_year_id: fiscalYearId },
    }),
}

// Year-end closing (bokslut)
const closingUrl = (fiscalYearId: number, path = '') => `/fiscal-years/${fiscalYearId}/closing${path}`

export const yearEndApi = {
  statuses: (companyId: number) =>
    api.get<YearClosingStatus[]>('/year-end/closings', { params: { company_id: companyId } }),
  overview: (fiscalYearId: number) => api.get<ClosingOverview>(closingUrl(fiscalYearId)),
  start: (fiscalYearId: number) => api.post<ClosingOverview>(closingUrl(fiscalYearId, '/start')),
  update: (fiscalYearId: number, data: ClosingUpdateInput) =>
    api.patch<ClosingOverview>(closingUrl(fiscalYearId), data),
  checks: (fiscalYearId: number) => api.get<ClosingChecks>(closingUrl(fiscalYearId, '/checks')),
  setReconciliation: (fiscalYearId: number, accountNumber: number, statementBalance: number | null, note?: string) =>
    api.put(closingUrl(fiscalYearId, `/reconciliations/${accountNumber}`), {
      statement_balance: statementBalance,
      note: note ?? null,
    }),
  setChecklistItem: (fiscalYearId: number, key: string, status: ClosingChecklistItem['status'], note?: string) =>
    api.put<ClosingChecklistItem[]>(closingUrl(fiscalYearId, `/checklist/${key}`), { status, note: note ?? null }),
  acknowledge: (fiscalYearId: number, code: string, note: string) =>
    api.post(closingUrl(fiscalYearId, '/acknowledgements'), { code, note }),
  removeAcknowledgement: (fiscalYearId: number, code: string) =>
    api.delete(closingUrl(fiscalYearId, `/acknowledgements/${code}`)),
  cashCutoff: (fiscalYearId: number) =>
    api.get<{ candidates: CutoffCandidate[]; booked: PlanEntry[] }>(closingUrl(fiscalYearId, '/cash-method-cutoff')),
  bookCashCutoff: (fiscalYearId: number, afterDeclaration = false) =>
    api.post<{ booked: PlanEntry[] }>(closingUrl(fiscalYearId, '/cash-method-cutoff'), {
      after_declaration: afterDeclaration,
    }),
  adjustments: (fiscalYearId: number) => api.get<ClosingAdjustments>(closingUrl(fiscalYearId, '/adjustments')),
  createAdjustment: (fiscalYearId: number, data: AdjustmentInput) =>
    api.post<ClosingAdjustments>(closingUrl(fiscalYearId, '/adjustments'), data),
  updateAdjustment: (fiscalYearId: number, id: number, data: Partial<AdjustmentInput>) =>
    api.patch<ClosingAdjustments>(closingUrl(fiscalYearId, `/adjustments/${id}`), data),
  deleteAdjustment: (fiscalYearId: number, id: number) =>
    api.delete<ClosingAdjustments>(closingUrl(fiscalYearId, `/adjustments/${id}`)),
  tax: (fiscalYearId: number) => api.get<ClosingTax>(closingUrl(fiscalYearId, '/tax')),
  plan: (fiscalYearId: number) => api.get<ClosingPlan>(closingUrl(fiscalYearId, '/plan')),
  summary: (fiscalYearId: number) => api.get<ClosingSummary>(closingUrl(fiscalYearId, '/summary')),
  complete: (fiscalYearId: number) =>
    api.post<{ overview: ClosingOverview; next_fiscal_year_created: boolean }>(closingUrl(fiscalYearId, '/complete'), {
      confirm: true,
    }),
  reopen: (fiscalYearId: number, reason: string) =>
    api.post<{ overview: ClosingOverview }>(closingUrl(fiscalYearId, '/reopen'), { reason }),
  appropriation: (fiscalYearId: number, meetingDate: string, dividend: number) =>
    api.post<{ overview: ClosingOverview; verification: PlanEntry }>(closingUrl(fiscalYearId, '/appropriation'), {
      meeting_date: meetingDate,
      dividend,
    }),
  setFiled: (fiscalYearId: number, kind: 'declaration' | 'annual_report', filedOn: string | null) =>
    api.put<ClosingOverview>(closingUrl(fiscalYearId, '/filed'), { kind, filed_on: filedOn }),
  markClosed: (fiscalYearId: number, note?: string) =>
    api.post<ClosingOverview>(`/fiscal-years/${fiscalYearId}/mark-closed`, { note: note ?? null }),
  carryOpeningBalances: (fiscalYearId: number) => api.post(`/fiscal-years/${fiscalYearId}/carry-opening-balances`),
  declaration: (fiscalYearId: number) => api.get<Declaration>(closingUrl(fiscalYearId, '/declaration')),
  sruFile: (fiscalYearId: number, which: 'info' | 'blanketter') =>
    api.get(closingUrl(fiscalYearId, `/declaration/sru/${which}`), { responseType: 'blob' }),
}

// Fiscal Years
export const fiscalYearApi = {
  list: (companyId: number) => api.get<FiscalYear[]>('/fiscal-years/', { params: { company_id: companyId } }),
  get: (id: number) => api.get<FiscalYear>(`/fiscal-years/${id}`),
  getCurrent: (companyId: number) => api.get<FiscalYear | null>(`/fiscal-years/current/by-company/${companyId}`),
  create: (data: Omit<FiscalYear, 'id' | 'is_current'>) => api.post<FiscalYear>('/fiscal-years/', data),
  update: (id: number, data: Partial<FiscalYear>) => api.patch<FiscalYear>(`/fiscal-years/${id}`, data),
  delete: (id: number) => api.delete(`/fiscal-years/${id}`),
  documents: (id: number) => api.get<EntityAttachment[]>(`/fiscal-years/${id}/documents`),
  addDocument: (id: number, kind: string, file: File) => {
    const formData = new FormData()
    formData.append('kind', kind)
    formData.append('file', file)
    return api.post<EntityAttachment>(`/fiscal-years/${id}/documents`, formData)
  },
  removeDocument: (id: number, attachmentId: number) => api.delete(`/fiscal-years/${id}/documents/${attachmentId}`),
  assignVerifications: (id: number) => api.post<{ message: string; verifications_assigned: number }>(`/fiscal-years/${id}/assign-verifications`),
  copyChartOfAccounts: (fiscalYearId: number, sourceFiscalYearId?: number) =>
    api.post<{
      message: string;
      source_fiscal_year_id: number;
      source_fiscal_year_label: string;
      target_fiscal_year_id: number;
      target_fiscal_year_label: string;
      accounts_copied: number;
    }>(`/fiscal-years/${fiscalYearId}/copy-chart-of-accounts`, null, {
      params: sourceFiscalYearId ? { source_fiscal_year_id: sourceFiscalYearId } : undefined,
    }),
}

// Accounts
export const accountApi = {
  list: (companyId: number, fiscalYearId: number, params?: { account_type?: string; active_only?: boolean }) =>
    api.get<Account[]>('/accounts/', { params: { company_id: companyId, fiscal_year_id: fiscalYearId, ...params } }),
  get: (id: number) => api.get<Account>(`/accounts/${id}`),
  create: (data: Omit<Account, 'id' | 'current_balance'>) =>
    api.post<Account>('/accounts/', data),
  update: (id: number, data: Partial<Account>) => api.patch<Account>(`/accounts/${id}`, data),
  delete: (id: number) => api.delete(`/accounts/${id}`),
  getLedger: (accountId: number, params?: { fiscal_year_id?: number; start_date?: string; end_date?: string }) =>
    api.get(`/accounts/${accountId}/ledger`, { params }),
}

// Verifications
export const verificationApi = {
  list: (
    companyId: number,
    params?: {
      fiscal_year_id?: number
      start_date?: string
      end_date?: string
      series?: string
      limit?: number
      offset?: number
    }
  ) =>
    api.get<VerificationListItem[]>('/verifications/', {
      params: { company_id: companyId, ...params },
    }),
  get: (id: number) => api.get<Verification>(`/verifications/${id}`),
  create: (data: Omit<Verification, 'id'>) => api.post<Verification>('/verifications/', data),
  update: (id: number, data: Partial<Verification>) =>
    api.patch<Verification>(`/verifications/${id}`, data),
  delete: (id: number) => api.delete(`/verifications/${id}`),
  reverse: (id: number, data?: { description?: string; transaction_date?: string }) =>
    api.post<Verification>(`/verifications/${id}/reverse`, data ?? {}),
  gaps: (companyId: number, fiscalYearId: number) =>
    api.get<VerificationGap[]>('/verifications/gaps', { params: { company_id: companyId, fiscal_year_id: fiscalYearId } }),
  explainGap: (data: { company_id: number; fiscal_year_id: number; series: string; verification_number: number; explanation: string }) =>
    api.post<VerificationGap>('/verifications/gaps/explain', data),
  // Attachment link methods
  listAttachments: (id: number) => api.get<EntityAttachment[]>(`/verifications/${id}/attachments`),
  linkAttachment: (id: number, attachmentId: number, role?: AttachmentRole) =>
    api.post<EntityAttachment>(`/verifications/${id}/attachments`, {
      attachment_id: attachmentId,
      role: role || 'supporting',
    }),
  unlinkAttachment: (id: number, attachmentId: number) =>
    api.delete(`/verifications/${id}/attachments/${attachmentId}`),
}

// Posting Templates
export const postingTemplateApi = {
  list: (companyId: number, params?: { skip?: number; limit?: number }) =>
    api.get<PostingTemplate[]>('/posting-templates/', {
      params: { company_id: companyId, ...params },
    }),
  get: (id: number) => api.get<PostingTemplate>(`/posting-templates/${id}`),
  create: (data: Omit<PostingTemplate, 'id' | 'created_at' | 'updated_at'>) =>
    api.post<PostingTemplate>('/posting-templates/', data),
  update: (id: number, data: Partial<PostingTemplate>) =>
    api.put<PostingTemplate>(`/posting-templates/${id}`, data),
  delete: (id: number) => api.delete(`/posting-templates/${id}`),
  execute: (id: number, request: TemplateExecutionRequest) =>
    api.post<TemplateExecutionResult>(`/posting-templates/${id}/execute`, request),
  reorder: (companyId: number, templateOrders: { id: number; sort_order: number }[]) =>
    api.patch(`/posting-templates/reorder?company_id=${companyId}`, templateOrders),
}

// Audit log (behandlingshistorik)
export const auditApi = {
  list: (params: { company_id?: number; table_name?: string; record_id?: number; limit?: number; offset?: number }) =>
    api.get<AuditLogEntry[]>('/audit-log/', { params }),
}

// Reports
export const reportApi = {
  aging: (companyId: number, kind: 'customer' | 'supplier', asOf?: string) =>
    api.get<AgingReport>('/reports/aging', { params: { company_id: companyId, kind, as_of: asOf } }),
  cashFlow: (companyId: number, fiscalYearId: number) =>
    api.get<CashFlowReport>('/reports/cash-flow', { params: { company_id: companyId, fiscal_year_id: fiscalYearId } }),
  balanceSheet: (companyId: number, fiscalYearId?: number) =>
    api.get<BalanceSheet>('/reports/balance-sheet', { params: { company_id: companyId, fiscal_year_id: fiscalYearId } }),
  incomeStatement: (companyId: number, fiscalYearId?: number) =>
    api.get<IncomeStatement>('/reports/income-statement', {
      params: { company_id: companyId, fiscal_year_id: fiscalYearId },
    }),
  generalLedger: (companyId: number, fiscalYearId?: number, startDate?: string, endDate?: string, accountNumbers?: string) =>
    api.get<GeneralLedger>('/reports/general-ledger', {
      params: {
        company_id: companyId,
        fiscal_year_id: fiscalYearId,
        start_date: startDate,
        end_date: endDate,
        account_numbers: accountNumbers,
      },
    }),
  vatReport: (companyId: number, fiscalYearId?: number, startDate?: string, endDate?: string, excludeVatSettlements?: boolean) =>
    api.get<VATReport>('/reports/vat-report', {
      params: {
        company_id: companyId,
        fiscal_year_id: fiscalYearId,
        start_date: startDate,
        end_date: endDate,
        exclude_vat_settlements: excludeVatSettlements,
      },
    }),
  vatReportXml: (companyId: number, startDate: string, endDate: string, excludeVatSettlements: boolean) =>
    api.get('/reports/vat-report-xml', {
      params: {
        company_id: companyId,
        start_date: startDate,
        end_date: endDate,
        exclude_vat_settlements: excludeVatSettlements,
      },
      responseType: 'blob',
    }),
  vatPeriods: (companyId: number, year: number) =>
    api.get<VATPeriodsResponse>('/reports/vat-periods', {
      params: { company_id: companyId, year },
    }),
  monthlyStatistics: (companyId: number, fiscalYearId: number, year: number) =>
    api.get<MonthlyStatistics>('/reports/monthly-statistics', {
      params: { company_id: companyId, fiscal_year_id: fiscalYearId, year },
    }),
  balanceSheetPdf: (companyId: number, fiscalYearId: number) =>
    api.get('/reports/balance-sheet', {
      params: { company_id: companyId, fiscal_year_id: fiscalYearId, format: 'pdf' },
      responseType: 'blob',
    }),
  incomeStatementPdf: (companyId: number, fiscalYearId: number) =>
    api.get('/reports/income-statement', {
      params: { company_id: companyId, fiscal_year_id: fiscalYearId, format: 'pdf' },
      responseType: 'blob',
    }),
  generalLedgerPdf: (companyId: number, fiscalYearId: number) =>
    api.get('/reports/general-ledger', {
      params: { company_id: companyId, fiscal_year_id: fiscalYearId, format: 'pdf' },
      responseType: 'blob',
    }),
}

// Customers
export const customerApi = {
  list: (companyId: number, activeOnly = true) =>
    api.get<Customer[]>('/customers/', { params: { company_id: companyId, active_only: activeOnly } }),
  get: (id: number) => api.get<Customer>(`/customers/${id}`),
  create: (data: Omit<Customer, 'id' | 'active'>) => api.post<Customer>('/customers/', data),
  update: (id: number, data: Partial<Customer>) => api.patch<Customer>(`/customers/${id}`, data),
  delete: (id: number) => api.delete(`/customers/${id}`),
}

// Suppliers
export const supplierApi = {
  list: (companyId: number, activeOnly = true) =>
    api.get<Supplier[]>('/suppliers/', { params: { company_id: companyId, active_only: activeOnly } }),
  get: (id: number) => api.get<Supplier>(`/suppliers/${id}`),
  create: (data: Omit<Supplier, 'id' | 'active'>) => api.post<Supplier>('/suppliers/', data),
  update: (id: number, data: Partial<Supplier>) => api.patch<Supplier>(`/suppliers/${id}`, data),
  delete: (id: number) => api.delete(`/suppliers/${id}`),
}

// Invoices (Outgoing)
export const invoiceApi = {
  list: (companyId: number, params?: { customer_id?: number; status?: string; fiscal_year_id?: number }) =>
    api.get<InvoiceListItem[]>('/invoices/', { params: { company_id: companyId, ...params } }),
  get: (id: number) => api.get<Invoice>(`/invoices/${id}`),
  create: (data: InvoiceCreateData) => api.post<Invoice>('/invoices/', data),
  update: (id: number, data: Partial<Invoice>) => api.patch<Invoice>(`/invoices/${id}`, data),
  send: (id: number) => api.post<Invoice>(`/invoices/${id}/send`),
  markPaid: (id: number, data: { paid_date: string; paid_amount?: number; bank_account_id?: number }) =>
    api.post<Invoice>(`/invoices/${id}/mark-paid`, data),
  cancel: (id: number) => api.post<Invoice>(`/invoices/${id}/cancel`),
  delete: (id: number) => api.delete(`/invoices/${id}`),
}

// Supplier Invoices (Incoming)
export const supplierInvoiceApi = {
  list: (companyId: number, params?: { supplier_id?: number; status?: string; fiscal_year_id?: number }) =>
    api.get<SupplierInvoiceListItem[]>('/supplier-invoices/', { params: { company_id: companyId, ...params } }),
  get: (id: number) => api.get<SupplierInvoice>(`/supplier-invoices/${id}`),
  create: (data: SupplierInvoiceCreateData) => api.post<SupplierInvoice>('/supplier-invoices/', data),
  update: (id: number, data: Partial<SupplierInvoice>) =>
    api.patch<SupplierInvoice>(`/supplier-invoices/${id}`, data),
  register: (id: number) => api.post<SupplierInvoice>(`/supplier-invoices/${id}/register`),
  markPaid: (id: number, data: { paid_date: string; paid_amount?: number; bank_account_id?: number }) =>
    api.post<SupplierInvoice>(`/supplier-invoices/${id}/mark-paid`, data),
  cancel: (id: number) => api.post<SupplierInvoice>(`/supplier-invoices/${id}/cancel`),
  delete: (id: number) => api.delete(`/supplier-invoices/${id}`),
  // Attachment link methods (new unified attachment system)
  listAttachments: (id: number) => api.get<EntityAttachment[]>(`/supplier-invoices/${id}/attachments`),
  linkAttachment: (id: number, attachmentId: number, role?: AttachmentRole) =>
    api.post<EntityAttachment>(`/supplier-invoices/${id}/attachments`, {
      attachment_id: attachmentId,
      role: role || 'original',
    }),
  unlinkAttachment: (id: number, attachmentId: number) =>
    api.delete(`/supplier-invoices/${id}/attachments/${attachmentId}`),
}

// Attachments (Unified attachment system)
export const attachmentApi = {
  upload: (companyId: number, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post<Attachment>('/attachments/', formData, {
      params: { company_id: companyId },
    })
  },
  get: (id: number) => api.get<Attachment>(`/attachments/${id}`),
  download: (id: number) => api.get(`/attachments/${id}/content`, { responseType: 'blob' }),
  previewPdfPage: (id: number, page: number, signal: AbortSignal) =>
    api.get<Blob>(`/attachments/${id}/preview`, { params: { page }, responseType: 'blob', signal }),
  delete: (id: number) => api.delete(`/attachments/${id}`),
  // All attachments, newest first. The server returns at most 1000 at a time.
  list: async (companyId: number) => {
    const pageSize = 1000
    const data: Attachment[] = []
    for (;;) {
      const page = await api.get<Attachment[]>('/attachments/', {
        params: { company_id: companyId, limit: pageSize, offset: data.length },
      })
      data.push(...page.data)
      if (page.data.length < pageSize) return { data }
    }
  },
}

// Proposals from an AI
export const proposalApi = {
  list: (companyId: number, status?: ProposalStatus, limit?: number) =>
    api.get<ProposalList>('/proposals/', { params: { company_id: companyId, status, limit } }),
  get: (id: number) => api.get<Proposal>(`/proposals/${id}`),
  update: (id: number, data: { payload?: Proposal['payload']; attachment_ids?: number[] }) =>
    api.patch<Proposal>(`/proposals/${id}`, data),
  /** The fingerprint is that of the preview the person has read */
  approve: (id: number, fingerprint: string) => api.post<Proposal>(`/proposals/${id}/approve`, { fingerprint }),
  reject: (id: number, note?: string) => api.post<Proposal>(`/proposals/${id}/reject`, { note }),
}

// One-time links for uploading a receipt without logging in
export const uploadLinkApi = {
  get: (token: string) => api.get<{ company_name: string; expires_at: string }>(`/upload-links/${token}`),
  upload: (token: string, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post<{ attachment_id: number; original_filename: string }>(`/upload-links/${token}`, formData)
  },
}

// AI programs that sign in to Reknir. The query is the one the program sent the person here with.
export const oauthApi = {
  settings: () => api.get<SignInSettings>('/oauth/settings'),
  turn: (enabled: boolean) => api.put<SignInSettings>('/oauth/settings', { enabled }),
  get: (query: Record<string, string>) => api.get<ConnectionRequest>('/oauth/authorize', { params: query }),
  decide: (data: Record<string, unknown> & { allow: boolean; company_ids: number[]; access_level: ConnectionLevel }) =>
    api.post<{ redirect_to: string }>('/oauth/authorize', data),
}

// SIE4 Import/Export
export const sie4Api = {
  preview: (companyId: number, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post<SIE4PreviewResponse>(`/sie4/preview/${companyId}`, formData)
  },
  import: (companyId: number, file: File, fiscalYearId?: number) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post<SIE4ImportResponse>(`/sie4/import/${companyId}`, formData, {
      params: fiscalYearId ? { fiscal_year_id: fiscalYearId } : undefined,
    })
  },
  export: (companyId: number, fiscalYearId: number, includeVerifications: boolean = true) => {
    return api.get(`/sie4/export/${companyId}`, {
      params: { fiscal_year_id: fiscalYearId, include_verifications: includeVerifications },
      responseType: 'blob',
    })
  },
}

// Default Accounts
export const defaultAccountApi = {
  list: (companyId: number) =>
    api.get<DefaultAccount[]>('/default-accounts/', { params: { company_id: companyId } }),
  create: (data: { company_id: number; account_type: string; account_id: number }) =>
    api.post<DefaultAccount>('/default-accounts/', data),
  update: (defaultAccountId: number, data: { account_id: number }) =>
    api.patch<DefaultAccount>(`/default-accounts/${defaultAccountId}`, data),
  delete: (defaultAccountId: number) =>
    api.delete(`/default-accounts/${defaultAccountId}`),
}

// Expenses
export const expenseApi = {
  list: (companyId: number, params?: { status_filter?: string; employee_name?: string; start_date?: string; end_date?: string }) =>
    api.get<Expense[]>('/expenses/', { params: { company_id: companyId, ...params } }),
  get: (id: number) => api.get<Expense>(`/expenses/${id}`),
  create: (data: ExpenseCreateData) => api.post<Expense>('/expenses/', data),
  update: (id: number, data: Partial<Expense>) => api.patch<Expense>(`/expenses/${id}`, data),
  delete: (id: number) => api.delete(`/expenses/${id}`),
  submit: (id: number) => api.post<Expense>(`/expenses/${id}/submit`),
  approve: (id: number) => api.post<Expense>(`/expenses/${id}/approve`),
  reject: (id: number) => api.post<Expense>(`/expenses/${id}/reject`),
  book: (id: number, employeePayableAccountId: number) =>
    api.post<Expense>(`/expenses/${id}/book`, null, { params: { employee_payable_account_id: employeePayableAccountId } }),
  markPaid: (id: number, paidDate: string, bankAccountId: number) =>
    api.post<Expense>(`/expenses/${id}/mark-paid`, null, { params: { paid_date: paidDate, bank_account_id: bankAccountId } }),
  // Attachment link methods (new unified attachment system)
  listAttachments: (id: number) => api.get<EntityAttachment[]>(`/expenses/${id}/attachments`),
  linkAttachment: (id: number, attachmentId: number, role?: AttachmentRole) =>
    api.post<EntityAttachment>(`/expenses/${id}/attachments`, {
      attachment_id: attachmentId,
      role: role || 'receipt',
    }),
  unlinkAttachment: (id: number, attachmentId: number) =>
    api.delete(`/expenses/${id}/attachments/${attachmentId}`),
}

// Backup & Restore
// Longer timeout for backup/restore operations (10 minutes)
const BACKUP_TIMEOUT = 10 * 60 * 1000

export const backupApi = {
  list: () => api.get<BackupInfo[]>('/backup/list'),

  create: () => api.post<BackupInfo>('/backup/create', null, {
    timeout: BACKUP_TIMEOUT,
  }),

  download: (filename: string) =>
    api.get(`/backup/download/${filename}`, { responseType: 'blob' }),

  delete: (filename: string) =>
    api.delete(`/backup/${filename}`),

  restoreFromServer: (filename: string) =>
    api.post<RestoreResponse>(`/backup/restore/${filename}`, null, {
      timeout: BACKUP_TIMEOUT,
    }),

  restoreFromUpload: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post<RestoreResponse>('/backup/restore', formData, {
      timeout: BACKUP_TIMEOUT,
    })
  },

  exportCompany: (companyId: number) =>
    api.get(`/backup/export-company/${companyId}`, { responseType: 'blob', timeout: BACKUP_TIMEOUT }),

  importCompany: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post<CompanyImportResponse>('/backup/import-company', formData, {
      timeout: BACKUP_TIMEOUT,
    })
  },

  getSchedule: () => api.get<BackupScheduleResponse>('/backup/schedule'),

  updateSchedule: (data: BackupScheduleUpdate) =>
    api.put<BackupScheduleResponse>('/backup/schedule', data),
}

// AI Assistant
export const aiApi = {
  getHealth: () => api.get<OllamaHealth>('/ai/health'),
  getSettings: () => api.get<AISettings>('/ai/settings'),
  updateSettings: (data: AISettingsUpdate) => api.put<AISettings>('/ai/settings', data),
  listModels: () => api.get<OllamaModel[]>('/ai/models'),
  listSessions: (companyId: number) =>
    api.get<ChatSession[]>('/ai/sessions', { params: { company_id: companyId } }),
  getSession: (sessionId: number) => api.get<ChatSessionDetail>(`/ai/sessions/${sessionId}`),
  deleteSession: (sessionId: number) => api.delete(`/ai/sessions/${sessionId}`),
  uploadFile: (companyId: number, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post<AIUpload>('/ai/chat/upload', formData, {
      params: { company_id: companyId },
    })
  },
  getUploadUrl: (uploadId: number) => `${API_BASE_URL}/ai/uploads/${uploadId}`,
  copyToAttachment: (uploadId: number) =>
    api.post<Attachment>(`/ai/uploads/${uploadId}/to-attachment`),
}

export default api
