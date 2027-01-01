// Swedish bookkeeping types

export enum AccountType {
  ASSET = 'asset',
  EQUITY_LIABILITY = 'equity_liability',
  REVENUE = 'revenue',
  COST_GOODS = 'cost_goods',
  COST_LOCAL = 'cost_local',
  COST_OTHER = 'cost_other',
  COST_PERSONNEL = 'cost_personnel',
  COST_MISC = 'cost_misc',
}

export enum AccountingBasis {
  ACCRUAL = 'accrual',
  CASH = 'cash',
}

export enum CompanyForm {
  LIMITED_COMPANY = 'limited_company',
  SOLE_TRADER = 'sole_trader',
}

export enum VATReportingPeriod {
  MONTHLY = 'monthly',
  QUARTERLY = 'quarterly',
  YEARLY = 'yearly',
}

export enum PaymentType {
  BANKGIRO = 'bankgiro',
  PLUSGIRO = 'plusgiro',
  BANK_ACCOUNT = 'bank_account',
}

export interface Company {
  id: number
  name: string
  org_number: string
  vat_number: string
  address?: string
  postal_code?: string
  city?: string
  phone?: string
  email?: string
  company_form?: CompanyForm | null
  fiscal_year_start: string
  fiscal_year_end: string
  accounting_basis: AccountingBasis
  vat_reporting_period: VATReportingPeriod
  is_vat_registered: boolean
  logo_filename?: string
  payment_type?: PaymentType | null
  bankgiro_number?: string | null
  plusgiro_number?: string | null
  clearing_number?: string | null
  account_number?: string | null
  iban?: string | null
  bic?: string | null
}

export interface FiscalYear {
  id: number
  company_id: number
  year: number
  label: string
  start_date: string
  end_date: string
  is_closed: boolean
  is_current: boolean
  /** Accounts in the year's chart; only set when the years are listed */
  account_count?: number | null
}

export interface Account {
  id: number
  company_id: number
  fiscal_year_id: number
  account_number: number
  name: string
  description?: string
  account_type: AccountType
  opening_balance: number
  current_balance: number
  active: boolean
  is_bas_account: boolean
}

export interface TransactionLine {
  id?: number
  verification_id?: number
  account_id: number
  account_number?: number
  account_name?: string
  debit: number
  credit: number
  description?: string
}

export interface Verification {
  id?: number
  company_id: number
  verification_number?: number
  series: string
  transaction_date: string
  registration_date?: string
  description: string
  locked?: boolean
  created_at?: string
  updated_at?: string
  transaction_lines: TransactionLine[]
  is_balanced?: boolean
  total_amount?: number
  reverses_verification_id?: number | null
  reversed_by_verification_id?: number | null
}

export interface VerificationGap {
  series: string
  verification_number: number
  explanation: string | null
}

export interface Deadline {
  kind: 'vat' | 'ink2' | 'ne' | 'annual_report' | 'annual_meeting'
  title: string
  period_start: string | null
  period_end: string | null
  due: string
  status: 'open' | 'locked' | 'past' | 'done'
  days_left: number
  note?: string | null
}

export interface PeriodLockEntry {
  id: number
  locked_through: string
  note: string | null
  created_by: number | null
  created_at: string
}

export interface PeriodLockStatus {
  locked_through: string | null
  history: PeriodLockEntry[]
}

export interface AuditLogEntry {
  id: number
  company_id: number | null
  user_email: string | null
  action: string
  table_name: string
  record_id: number | null
  summary: string
  changes: Record<string, [unknown, unknown]> | null
  created_at: string
}

export interface AgingBucket {
  key: string
  label: string
  amount: number
}

export interface AgingParty {
  name: string
  total: number
  not_due: number
  d1_30: number
  d31_60: number
  d61_90: number
  d90_plus: number
}

export interface AgingInvoice {
  id: number
  number: string
  party: string
  invoice_date: string
  due_date: string
  days_overdue: number
  open_amount: number
  bucket: string
}

export interface AgingReport {
  kind: 'customer' | 'supplier'
  as_of: string
  buckets: AgingBucket[]
  total: number
  parties: AgingParty[]
  invoices: AgingInvoice[]
}

export interface CashFlowMonth {
  month: string
  inflow: number
  outflow: number
  net: number
  closing: number
  by_category: Record<string, number>
}

export interface CashFlowReport {
  fiscal_year_id: number
  start_date: string
  end_date: string
  cash_accounts: number[]
  opening: number
  closing: number
  categories: { key: string; label: string }[]
  months: CashFlowMonth[]
}

export interface VerificationListItem {
  id: number
  fiscal_year_id: number
  verification_number: number
  series: string
  transaction_date: string
  description: string
  total_amount: number
  locked: boolean
  attachment_count: number
}

// Posting Templates
export interface PostingTemplateLine {
  id?: number
  template_id?: number
  account_number: number
  formula: string
  description?: string
  sort_order: number
}

export interface PostingTemplate {
  id?: number
  company_id: number
  name: string
  description: string
  default_series?: string
  default_journal_text?: string
  created_at?: string
  updated_at?: string
  template_lines: PostingTemplateLine[]
}

export interface PostingTemplateListItem {
  id: number
  name: string
  description: string
  default_series?: string
  created_at: string
  updated_at: string
  line_count: number
  sort_order?: number
}

export interface TemplateExecutionRequest {
  amount: number
  fiscal_year_id: number
  transaction_date?: string
  description_override?: string
}

export interface TemplateExecutionLine {
  account_id: number
  debit: number
  credit: number
  description?: string
}

export interface TemplateExecutionResult {
  template_id: number
  template_name: string
  amount: number
  posting_lines: TemplateExecutionLine[]
  total_debit: number
  total_credit: number
  is_balanced: boolean
}

export interface BalanceSheet {
  company_id: number
  report_type: string
  assets: {
    accounts: Array<{ account_number: number; name: string; balance: number }>
    total: number
  }
  liabilities: {
    accounts: Array<{ account_number: number; name: string; balance: number }>
    total: number
  }
  equity: {
    accounts: Array<{ account_number: number; name: string; balance: number }>
    total: number
  }
  current_year_result: number
  result_booked_to_equity?: number
  total_liabilities_and_equity: number
  balanced: boolean
}

export interface IncomeStatement {
  company_id: number
  report_type: string
  revenue: {
    accounts: Array<{ account_number: number; name: string; balance: number }>
    total: number
  }
  expenses: {
    accounts: Array<{ account_number: number; name: string; balance: number }>
    total: number
  }
  profit_loss: number
}

export interface GeneralLedgerAccountSummary {
  account_id: number
  account_number: number
  account_name: string
  opening_balance: number
  period_debit: number
  period_credit: number
  closing_balance: number
  transaction_count: number
}

export interface GeneralLedger {
  company_id: number
  report_type: string
  start_date: string
  end_date: string
  accounts: GeneralLedgerAccountSummary[]
  account_count: number
}

// Invoice management types

export enum InvoiceStatus {
  DRAFT = 'draft',
  ISSUED = 'issued',
  CANCELLED = 'cancelled',
}

export enum PaymentStatus {
  UNPAID = 'unpaid',
  PARTIALLY_PAID = 'partially_paid',
  PAID = 'paid',
}

export interface Customer {
  id: number
  company_id: number
  name: string
  org_number?: string
  contact_person?: string
  email?: string
  phone?: string
  address?: string
  postal_code?: string
  city?: string
  country: string
  payment_terms_days: number
  active: boolean
}

export interface Supplier {
  id: number
  company_id: number
  name: string
  org_number?: string
  contact_person?: string
  email?: string
  phone?: string
  address?: string
  postal_code?: string
  city?: string
  country: string
  payment_terms_days: number
  payment_type?: PaymentType | null
  bankgiro_number?: string | null
  plusgiro_number?: string | null
  clearing_number?: string | null
  account_number?: string | null
  iban?: string | null
  bic?: string | null
  active: boolean
}

export interface InvoiceLine {
  id?: number
  invoice_id?: number
  description: string
  quantity: number
  unit: string
  unit_price: number
  vat_rate: number
  account_id?: number
  net_amount?: number
  vat_amount?: number
  total_amount?: number
}

export interface InvoiceCreateData {
  company_id: number
  customer_id: number
  invoice_date: string
  due_date: string
  reference?: string
  our_reference?: string
  notes?: string
  message?: string
  invoice_series?: string
  invoice_lines: Omit<InvoiceLine, 'id' | 'invoice_id' | 'net_amount' | 'vat_amount' | 'total_amount'>[]
}

export interface SupplierInvoiceCreateData {
  company_id: number
  supplier_id: number
  supplier_invoice_number: string
  invoice_date: string
  due_date: string
  ocr_number?: string
  reference?: string
  notes?: string
  supplier_invoice_lines: Omit<InvoiceLine, 'id' | 'invoice_id' | 'net_amount' | 'vat_amount' | 'total_amount'>[]
  /** Save it even if the supplier already has an invoice with this number (otherwise 409) */
  allow_duplicate?: boolean
  vat_type?: SupplierVatType
}

/** Who accounts for the VAT: the seller, or the buyer for what comes from another EU country */
export type SupplierVatType = 'domestic' | 'eu_goods' | 'eu_services'

export interface ExpenseCreateData {
  company_id: number
  employee_name: string
  expense_date: string
  description: string
  amount: number
  vat_amount: number
  expense_account_id?: number | null
  vat_account_id?: number | null
}

export interface InvoicePayment {
  id: number
  invoice_id: number
  payment_date: string
  amount: number
  verification_id?: number
  bank_account_id?: number
  reference?: string
  notes?: string
  created_at: string
}

export interface SupplierInvoicePayment {
  id: number
  supplier_invoice_id: number
  payment_date: string
  amount: number
  verification_id?: number
  bank_account_id?: number
  reference?: string
  notes?: string
  created_at: string
}

export interface Invoice {
  id: number
  company_id: number
  customer_id: number
  invoice_number: number
  invoice_series: string
  invoice_date: string
  due_date: string
  paid_date?: string
  reference?: string
  our_reference?: string
  total_amount: number
  vat_amount: number
  net_amount: number
  status: InvoiceStatus
  payment_status: PaymentStatus
  paid_amount: number
  notes?: string
  message?: string
  invoice_verification_id?: number
  payment_verification_id?: number
  pdf_path?: string
  payment_type?: PaymentType
  bankgiro_number?: string
  plusgiro_number?: string
  clearing_number?: string
  account_number?: string
  iban?: string
  bic?: string
  created_at: string
  updated_at: string
  sent_at?: string
  invoice_lines: InvoiceLine[]
  payments?: InvoicePayment[]
}

export interface InvoiceListItem {
  id: number
  invoice_number: number
  invoice_series: string
  invoice_date: string
  due_date: string
  customer_id: number
  customer_name: string
  total_amount: number
  status: InvoiceStatus
  payment_status: PaymentStatus
  paid_amount: number
}

export interface SupplierInvoice {
  id: number
  company_id: number
  supplier_id: number
  supplier_invoice_number: string
  our_invoice_number?: number
  invoice_date: string
  due_date: string
  paid_date?: string
  total_amount: number
  vat_amount: number
  net_amount: number
  status: InvoiceStatus
  payment_status: PaymentStatus
  paid_amount: number
  ocr_number?: string
  reference?: string
  notes?: string
  invoice_verification_id?: number
  payment_verification_id?: number
  created_at: string
  updated_at: string
  supplier_invoice_lines: InvoiceLine[]
  payments?: SupplierInvoicePayment[]
}

export interface SupplierInvoiceListItem {
  id: number
  our_invoice_number?: number
  supplier_invoice_number: string
  invoice_date: string
  due_date: string
  supplier_id: number
  supplier_name: string
  total_amount: number
  status: InvoiceStatus
  payment_status: PaymentStatus
  paid_amount: number
}

// Default Accounts & SIE4

export enum DefaultAccountType {
  REVENUE_25 = 'revenue_25',
  REVENUE_12 = 'revenue_12',
  REVENUE_6 = 'revenue_6',
  REVENUE_0 = 'revenue_0',
  VAT_OUTGOING_25 = 'vat_outgoing_25',
  VAT_OUTGOING_12 = 'vat_outgoing_12',
  VAT_OUTGOING_6 = 'vat_outgoing_6',
  VAT_INCOMING_25 = 'vat_incoming_25',
  VAT_INCOMING_12 = 'vat_incoming_12',
  VAT_INCOMING_6 = 'vat_incoming_6',
  ACCOUNTS_RECEIVABLE = 'accounts_receivable',
  ACCOUNTS_PAYABLE = 'accounts_payable',
  EXPENSE_DEFAULT = 'expense_default',
}

export interface DefaultAccount {
  id: number
  company_id: number
  account_type: DefaultAccountType
  account_id: number
  account_number?: number
  account_name?: string
}

export interface SIE4PreviewResponse {
  can_import: boolean
  fiscal_year_start: string | null
  fiscal_year_end: string | null
  fiscal_year_exists: boolean
  existing_fiscal_year_id: number | null
  will_create_fiscal_year: boolean
  accounts_count: number
  verifications_count: number
  blocking_errors: string[]
  warnings: string[]
}

export interface SIE4ImportResponse {
  success: boolean
  message: string
  accounts_created: number
  accounts_updated: number
  verifications_created: number
  verifications_skipped: number
  default_accounts_configured: number
  fiscal_year_id: number | null
  fiscal_year_created: boolean
  errors: string[]
  warnings: string[]
}

export interface VATReport {
  company_id: number
  report_type: string
  start_date: string | null
  end_date: string | null
  outgoing_vat: {
    accounts: Array<{ account_number: number; name: string; amount: number }>
    total: number
  }
  incoming_vat: {
    accounts: Array<{ account_number: number; name: string; amount: number }>
    total: number
  }
  net_vat: number
  pay_or_refund: 'pay' | 'refund' | 'zero'
  declaration: {
    form: string
    boxes: Array<{
      box: string
      element: string
      label: string
      kind: 'sales' | 'purchases' | 'output_vat' | 'input_vat' | 'net'
      amount: number
      whole: number
      accounts: Array<{ account_number: number; name: string; amount: number }>
    }>
    net_whole: number
    warnings: string[]
    unmapped_accounts: Array<{ account_number: number; name: string; amount: number }>
  }
  debug_info?: {
    excluded_settlement_verifications: number
    verifications: Array<{
      id: number
      verification_number: number
      series: string
      transaction_date: string
      description: string
      transaction_lines: Array<{
        account_number: number
        account_name: string
        debit: number
        credit: number
        is_vat_account: boolean
      }>
    }>
  }
}

export interface VATPeriod {
  name: string
  start_date: string
  end_date: string
  period_type: 'monthly' | 'quarterly' | 'yearly'
}

export interface VATPeriodsResponse {
  company_id: number
  year: number
  reporting_period: string
  periods: VATPeriod[]
}

// Expenses

export enum ExpenseStatus {
  DRAFT = 'draft',
  SUBMITTED = 'submitted',
  APPROVED = 'approved',
  PAID = 'paid',
  REJECTED = 'rejected',
}

export interface Expense {
  id: number
  company_id: number
  employee_name: string
  expense_date: string
  description: string
  amount: number
  vat_amount: number
  expense_account_id?: number | null
  vat_account_id?: number | null
  status: ExpenseStatus
  approved_date?: string
  paid_date?: string
  verification_id?: number
  created_at: string
  updated_at: string
}

// Monthly Statistics

export interface MonthlyData {
  month: number
  month_name: string
  revenue: number
  expenses: number
  profit: number
}

export interface YTDTotals {
  revenue: number
  expenses: number
  profit: number
}

export interface MonthlyStatistics {
  monthly_data: MonthlyData[]
  ytd_totals: YTDTotals
}

// Attachments

export enum AttachmentStatus {
  CREATED = 'created',
  UPLOADED = 'uploaded',
  PROCESSING = 'processing',
  READY = 'ready',
  REJECTED = 'rejected',
}

export enum AttachmentRole {
  ORIGINAL = 'original',
  RECEIPT = 'receipt',
  SUPPORTING = 'supporting',
  CONTRACT = 'contract',
  ANNUAL_REPORT = 'annual_report',
  TAX_RETURN = 'tax_return',
  YEAR_END_STATEMENT = 'year_end_statement',
  MEETING_MINUTES = 'meeting_minutes',
}

export enum EntityType {
  SUPPLIER_INVOICE = 'supplier_invoice',
  INVOICE = 'invoice',
  EXPENSE = 'expense',
  VERIFICATION = 'verification',
  FISCAL_YEAR = 'fiscal_year',
}

export interface AttachmentLinkItem {
  entity_type: EntityType
  entity_id: number
  role: AttachmentRole
}

export interface Attachment {
  id: number
  company_id: number
  original_filename: string
  storage_filename: string
  mime_type: string
  size_bytes: number
  checksum_sha256?: string
  status: AttachmentStatus
  rejection_reason?: string
  created_at: string
  created_by: number
  links?: AttachmentLinkItem[]
  /** The proposal that waits with it */
  proposal_id?: number | null
}

export interface EntityAttachment {
  link_id: number
  attachment_id: number
  role: AttachmentRole
  sort_order: number
  created_at: string
  original_filename: string
  mime_type: string
  size_bytes: number
  status: AttachmentStatus
  removal_refused?: string | null // why it cannot be removed from what it is linked to
}

// Backup & Restore

export interface BackupInfo {
  created_at: string
  app_version: string
  schema_version: string
  filename: string
  size_bytes: number
  format?: 'json' | 'sql'
  scope?: string | null
  companies?: string[]
  counts?: Record<string, number>
  warnings?: string[]
}

export interface CompanyImportResponse {
  company_ids: number[]
  created: Record<string, number>
  warnings: string[]
}

export interface RestoreResponse {
  success: boolean
  backup_filename: string
  message: string
  stages_completed: string[]
  warnings?: string[]
}

export interface BackupScheduleResponse {
  enabled: boolean
  interval_hours: number
  max_backups: number
  preferred_time: string
  last_backup_at: string | null
  next_backup_at: string | null
}

export interface BackupScheduleUpdate {
  enabled?: boolean
  interval_hours?: number
  max_backups?: number
  preferred_time?: string
}

// AI Assistant

export interface AISettings {
  ai_enabled: boolean
  ollama_url: string
  ollama_model: string
  system_prompt: string | null
  updated_at: string
}

export interface AISettingsUpdate {
  ai_enabled?: boolean
  ollama_url?: string
  ollama_model?: string
  system_prompt?: string | null
}

export interface OllamaModel {
  name: string
  size: number | null
  parameter_size: string | null
  quantization_level: string | null
  modified_at: string | null
}

export interface OllamaHealth {
  reachable: boolean
  model_available: boolean | null
  model_name: string | null
  error: string | null
}

export interface ChatSession {
  id: number
  title: string
  message_count: number
  created_at: string
  updated_at: string
}

export interface ChatMessage {
  id: number
  session_id: number
  role: 'user' | 'assistant' | 'tool_call' | 'tool_result' | 'image_extraction'
  content: string | null
  tool_name: string | null
  tool_args: string | null
  tool_status: 'pending' | 'approved' | 'denied' | 'executed' | 'error' | null
  attachment_ids: string | null
  created_at: string
}

export interface ChatSessionDetail {
  id: number
  title: string
  created_at: string
  updated_at: string
  messages: ChatMessage[]
}

export interface ToolProposal {
  message_id: number
  tool_name: string
  display_name: string
  tool_args: Record<string, unknown>
  round: number
  ai_upload_ids?: number[]
}

export interface AIUpload {
  id: number
  original_filename: string
  mime_type: string
  size_bytes: number
  created_at: string
}

// =============================================================================
// Fixed asset register (anläggningsregister)
// =============================================================================

export interface AssetCategory {
  key: string
  label: string
  asset_account: number
  accumulated_account: number
  expense_account: number
}

export interface FixedAssetYear {
  fiscal_year_id: number
  fiscal_year_label: string
  accumulated_start: number
  depreciation: number
  accumulated_end: number
  book_value_end: number
  booked: boolean
  disposed_in_year: boolean
}

export interface FixedAsset {
  id: number
  company_id: number
  name: string
  description?: string | null
  category: string
  category_label: string
  asset_account: number
  accumulated_account: number
  expense_account: number
  acquisition_date: string
  acquisition_cost: number
  residual_value: number
  useful_life_months: number
  opening_accumulated_depreciation: number
  opening_accumulated_as_of?: string | null
  purchase_verification_id?: number | null
  purchase_verification_label?: string | null
  disposed_date?: string | null
  disposal_amount?: number | null
  disposal_verification_id?: number | null
  has_booked_depreciation: boolean
  year?: FixedAssetYear | null
}

export interface FixedAssetPlanRow {
  label: string
  start_date: string
  end_date: string
  fiscal_year_id?: number | null
  depreciation: number
  accumulated: number
  book_value: number
  status: 'booked' | 'pending' | 'plan'
}

export interface FixedAssetDetail extends FixedAsset {
  plan: FixedAssetPlanRow[]
}

export interface AssetReconciliationRow {
  account_number: number
  name: string
  kind: 'asset' | 'accumulated'
  register: number
  ledger: number
  difference: number
}

export interface FixedAssetRegister {
  fiscal_year_id: number
  fiscal_year_label: string
  fiscal_year_end: string
  assets: FixedAsset[]
  totals: {
    acquisition_cost: number
    depreciation: number
    accumulated_end: number
    book_value_end: number
  }
  depreciation_booked: boolean
  reconciliation: AssetReconciliationRow[]
  reconciled: boolean
  half_price_base_amount: number
  categories: AssetCategory[]
}

export interface PurchaseCandidate {
  verification_id: number
  label: string
  transaction_date: string
  description: string
  account_number: number
  amount: number
  // what the asset gets when it stays on the account it was bought on
  category: string
  accumulated_account: number
}

export interface FixedAssetInput {
  company_id: number
  name: string
  description?: string | null
  category: string
  // only when they differ from the category's accounts
  asset_account?: number
  accumulated_account?: number
  acquisition_date: string
  acquisition_cost: number
  residual_value: number
  useful_life_months: number
  opening_accumulated_depreciation: number
  opening_accumulated_as_of?: string | null
  purchase_verification_id?: number | null
}

export interface FixedAssetDisposeInput {
  disposed_date: string
  sale_amount: number
  vat_amount: number
  counter_account: number
}

// =============================================================================
// Year-end closing (bokslut)
// =============================================================================

export type ClosingStatus = 'not_started' | 'in_progress' | 'completed' | 'closed_elsewhere'

export interface ClosingStep {
  number: number
  key: 'check' | 'adjust' | 'tax' | 'review' | 'complete'
  label: string
}

export interface CompanyFormProfile {
  form: CompanyForm
  label: string
  short_label: string
  result_account: number
  carried_result_account: number
  books_income_tax: boolean
  periodiseringsfond_in_books: boolean
  periodiseringsfond_max_rate: string
  has_profit_appropriation: boolean
  requires_calendar_year: boolean
  tax_return: 'INK2' | 'NE'
  tax_return_label: string
  annual_report_required: boolean
  annual_meeting_required: boolean
  description: string
}

export interface ClosingAcknowledgement {
  code: string
  note: string
  user: string | null
  at: string
}

export interface ClosingOverview {
  fiscal_year: { id: number; label: string; start_date: string; end_date: string; is_closed: boolean }
  status: ClosingStatus
  current_step: number
  steps: ClosingStep[]
  year_ended: boolean
  company: {
    name: string
    org_number: string
    company_form: CompanyForm | null
    accounting_basis: AccountingBasis
    is_vat_registered: boolean
    vat_reporting_period: VATReportingPeriod
  }
  profile: CompanyFormProfile | null
  suggested_company_form: CompanyForm | null
  series: string | null
  completed_at: string | null
  completed_by: string | null
  declaration_filed_on: string | null
  annual_report_filed_on: string | null
  meeting_date: string | null
  dividend: number | null
  appropriation_verification_id: number | null
  acknowledgements: ClosingAcknowledgement[]
  events: { event: string; reason: string | null; user_name: string | null; created_at: string }[]
  previous_year: { id: number; label: string; is_closed: boolean; status: ClosingStatus } | null
  deadlines: Deadline[]
  appropriation_base: { retained: number; carried: number; free_equity: number; meeting_year_label: string } | null
  can_reopen: boolean
  is_admin: boolean
}

export interface ClosingCheckAction {
  type: 'link' | 'mark_closed' | 'carry_opening_balances' | 'cash_cutoff' | 'anchor'
  label: string
  to?: string
  fiscal_year_id?: number
}

export interface ClosingCheck {
  code: string
  severity: 'ok' | 'warning' | 'blocking'
  title: string
  detail: string
  action: ClosingCheckAction | null
  acknowledged: ClosingAcknowledgement | null
}

export interface ClosingReconciliation {
  account_number: number
  name: string
  kind: 'bank' | 'cash' | 'tax_account'
  source: string
  ledger_balance: number
  statement_balance: number | null
  difference: number | null
  status: 'ok' | 'differs' | 'missing'
  note: string | null
  updated_by: string | null
}

export interface ClosingChecklistItem {
  key: string
  title: string
  hint: string | null
  link: string | null
  status: 'open' | 'done' | 'not_applicable'
  note: string | null
  updated_by: string | null
}

export interface CutoffCandidate {
  kind: 'customer' | 'supplier'
  id: number
  label: string
  invoice_date: string
  total_amount: number
  vat_amount: number
  open_amount: number
  open_vat: number
  later_payments: { date: string; amount: number }[]
}

export interface ClosingChecks {
  checks: ClosingCheck[]
  counts: { ok: number; warning: number; acknowledged: number; blocking: number }
  reconciliations: ClosingReconciliation[]
  checklist: ClosingChecklistItem[]
  cash_cutoff: CutoffCandidate[]
  cash_cutoff_locked: boolean
}

export interface AdjustmentKind {
  key: string
  label: string
  description: string
  posting: string
  debit_account: number | null
  credit_account: number | null
  reverse_next_year: boolean
  amount_is_balance: boolean
}

export interface ClosingAdjustment {
  id: number
  kind: string
  kind_label: string
  description: string
  debit_account: number
  debit_account_name: string
  credit_account: number
  credit_account_name: string
  amount: number
  reverse_next_year: boolean
  result_effect: number
}

// An account a stock is kept on, and the account its change is booked on
export interface StockAccount {
  account: number
  change_account: number
}

export interface ClosingAdjustments {
  kinds: AdjustmentKind[]
  adjustments: ClosingAdjustment[]
  depreciation: {
    assets: {
      id: number
      name: string
      acquisition_date: string
      acquisition_cost: number
      depreciation: number
      expense_account: number
      accumulated_account: number
    }[]
    total: number
  }
  result: { before_closing: number; depreciation: number; adjustments: number; after_adjustments: number }
  accrual_limit: number
  accrual_help: string
  stock_accounts: StockAccount[]
  stock_exempt_up_to: number | null
  other_accounts: number[]
  vacation_social_fee_rate: number
  account_names: Record<string, string>
  balances: Record<string, number>
}

export interface AdjustmentInput {
  kind: string
  description: string
  debit_account: number
  credit_account: number
  amount: number
  reverse_next_year?: boolean
}

export interface ClosingFund {
  account_number: number
  name: string
  year: number | null
  opening: number
  balance: number
  reverse_by_year: number | null
  mandatory: boolean
  reverse: boolean
  reversible: boolean
  uplift_rate: number
}

export interface TaxAccountRow {
  account_number: number
  name: string
  amount: number
}

export type ContributionCategoryKey = 'full' | 'pension_only' | 'none' | 'passive'

export interface ClosingTaxComputation {
  kind: 'INK2' | 'NE'
  result_after_adjustments?: number
  fund_reversals?: number
  other_dispositions?: number
  non_deductible: number
  non_deductible_extra: number
  non_deductible_accounts: (TaxAccountRow & { included: boolean })[]
  tax_free: number
  tax_free_extra: number
  tax_free_accounts: (TaxAccountRow & { included: boolean })[]
  // särskild löneskatt on pension costs; null when there are none
  pension_tax?: {
    base: number
    base_auto: number
    base_overridden: boolean
    rate: number
    tax: number
    booked_before: number
    to_book: number
    overbooked: number
  } | null
  previous_loss: number
  previous_loss_auto: number
  previous_loss_overridden: boolean
  funds_at_start?: number
  schablon_rate?: number
  schablon?: number
  schablon_months?: number
  uplift?: number
  taxable_before_allocation?: number
  max_allocation: number
  allocation: number
  allocation_choice: 'max' | 'none' | 'custom'
  fund_account?: number
  taxable?: number
  tax_base?: number
  tax_rate?: number
  tax?: number
  booked_tax_before?: number
  loss_carried_forward: number
  rates_estimated: boolean
  ne?: Record<string, number>
  // enskild firma: what the NE figures are built on
  contribution_category?: {
    key: ContributionCategoryKey
    source: 'chosen' | 'birth_year' | 'default'
    suggested: ContributionCategoryKey
    deduction_rate: number
    below_floor: boolean
  }
  contribution_categories?: { key: ContributionCategoryKey; label: string; contribution_rate: number }[]
  simplified_accounts?: { value: boolean; suggested: boolean; turnover: number; limit: number }
  ink1?: { row: string; point: string; label: string }
  ne_from_previous_closing?: string | null
  ne_overridden?: Record<string, boolean>
}

export interface ClosingTax {
  booked: boolean
  form: CompanyForm | null
  result_before_closing: number
  depreciation: number
  adjustments_effect: number
  result_after_adjustments: number
  final_result: number
  tax: ClosingTaxComputation
  funds: ClosingFund[]
  rates: { year: number; schablon_rate: number; corporate_tax_rate: number; estimated: boolean }
  notes?: string[]
  voluntary_reversals?: number[]
  control_balance?: { equity: number; from_untaxed_reserves: number; share_capital: number; needed: boolean }
  equity?: { rows: TaxAccountRow[]; total: number }
}

export interface ClosingUpdateInput {
  current_step?: number
  pfond_choice?: 'max' | 'none' | 'custom'
  pfond_amount?: number | null
  voluntary_reversals?: number[]
  non_deductible_extra?: number | null
  tax_free_extra?: number | null
  excluded_tax_accounts?: number[]
  pension_base_override?: number | null
  ne_simplified_accounts?: boolean | null
  previous_loss_override?: number | null
  ne_fund_reversal?: number | null
  ne_previous_self_employment_deduction?: number | null
  ne_assessed_contributions?: number | null
  ne_contribution_category?: ContributionCategoryKey | null
}

export interface PlanLine {
  account_number: number
  account_name: string
  debit: number
  credit: number
  description: string | null
}

export interface PlanEntry {
  key?: string
  id?: number
  label: string
  description: string
  transaction_date: string
  amount: number
  lines: PlanLine[]
  reversed?: boolean
}

export interface ClosingPlan {
  booked: boolean
  series: string
  closing_entries: PlanEntry[]
  next_year_entries: PlanEntry[]
  next_year_label: string | null
  next_year_start: string
  total: number
  final_result: number
  result_accounts_closed: boolean
  notes: string[]
}

export interface ClosingSummary {
  checks: { ok: number; warning: number; acknowledged: number; blocking: number }
  checklist: { done: number; total: number }
  reconciliation: { ok: boolean; rows: number }
  tax: number | null
  allocation: number | null
  final_result: number
  can_complete: boolean
  blocking: string[]
  warnings: string[]
  open_checklist: string[]
}

export interface DeclarationField {
  code: string
  row: string
  label: string
  amount: number
}

export interface Declaration {
  form: 'INK2' | 'NE'
  preliminary: boolean
  period: { start: string; end: string }
  blocks: { form: string; title: string; fields: DeclarationField[] }[]
}

export interface YearClosingStatus {
  fiscal_year_id: number
  status: ClosingStatus
  current_step: number
  completed_at: string | null
  declaration_filed_on: string | null
  annual_report_filed_on: string | null
}

// Proposals (förslag): made by an AI, booked when a person approves them

export type ProposalKind =
  | 'verification'
  | 'supplier_invoice'
  | 'customer_invoice'
  | 'payment'
  | 'expense'
  | 'reversal'

export type ProposalStatus = 'pending' | 'approved' | 'rejected' | 'withdrawn'

export interface ProposalListItem {
  id: number
  kind: ProposalKind
  status: ProposalStatus
  title: string
  summary: string
  transaction_date: string
  amount: number
  has_document: boolean
  needs_document: boolean
  created_at: string
  created_by_name?: string | null
  decision_note?: string | null
  verifications: { number: string; fiscal_year: string | null }[]
}

export interface ProposalList {
  items: ProposalListItem[]
  counts: Record<ProposalStatus, number>
}

export interface ProposalLine {
  account_number: number
  account_name: string
  debit: number
  credit: number
  description?: string | null
  new_account: boolean
}

/** The form a step can be changed in */
export type ProposalEdit = ProposalKind | 'supplier' | 'customer'

export interface ProposalStep {
  kind: 'supplier' | 'customer' | 'supplier_invoice' | 'customer_invoice' | 'verification' | 'payment' | 'expense'
  title: string
  lead: string
  edit: ProposalEdit | null
  facts: { label: string; value: string }[]
  lines?: ProposalLine[]
  /** Set when it has been approved: what the step became */
  record?: { type: string; id: number }
  number?: string
}

export interface ProposalPreview {
  steps: ProposalStep[]
  vat: { boxes: { box: string; label: string; amount: number }[]; to_pay: number } | null
  checks: { ok: boolean; text: string }[]
  notes: string[]
  /** Why it cannot be approved now */
  problem: string | null
  fingerprint: string
}

export interface ProposalDocument {
  attachment_id: number
  original_filename: string
  mime_type: string
  size_bytes: number
  created_at: string
}

export interface Proposal extends ProposalListItem {
  company_id: number
  reason: string
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- one shape per kind, see backend/app/schemas/proposal.py
  payload: Record<string, any>
  preview: ProposalPreview
  documents: ProposalDocument[]
  edited_by_name?: string | null
  edited_at?: string | null
  decided_by_name?: string | null
  decided_at?: string | null
}

// AI programs that sign in to Reknir
export interface SignInSettings {
  enabled: boolean
  /** False when Reknir has no address with https */
  possible: boolean
}

export type ConnectionLevel = 'read' | 'propose'

export interface ConnectionRequest {
  client_name: string
  /** Where the answer is sent. The name can be made up, this cannot. */
  host: string
  is_this_computer: boolean
  /** What the program may do today, if it has been let in before */
  current: { access_level: ConnectionLevel; company_ids: number[] } | null
}
