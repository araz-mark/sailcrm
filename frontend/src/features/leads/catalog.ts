/**
 * Labels for the option slugs the marketing site emits.
 *
 * Each page sets `services` / `sectors` before including
 * `partials/_enquiry_form.html`, so the visitor's choices are slugs
 * (`self-assessment-tax-return`). The CRM shows the label and offers the same
 * choices when staff reclassify a lead.
 *
 * A service or sector added to a page belongs here too; values already stored
 * on an old lead still render through the raw-slug fallback in
 * `serviceLabel` / `sectorLabel`.
 */

export interface Option {
  value: string
  label: string
}

export const sectorOptions: Option[] = [
  { value: 'medical-gp', label: 'Medical / GP' },
  { value: 'medical-consultant', label: 'Medical / Consultant' },
  { value: 'medical-registrar', label: 'Medical / Registrar' },
  { value: 'medical-locum', label: 'Medical / Locum' },
  { value: 'opticians', label: 'Opticians' },
  { value: 'dental', label: 'Dental' },
  { value: 'pharmacists', label: 'Pharmacists' },
  { value: 'small-business', label: 'Small business' },
  { value: 'property-business', label: 'Property business' },
  { value: 'other', label: 'Other' },
]

const serviceLabels: Record<string, string> = {
  '60-day-capital-gains-tax-return': '60-day Capital Gains Tax return',
  'accounts-and-bookkeeping': 'Accounts and bookkeeping',
  'allowable-expenses': 'Allowable expenses',
  'annual-accounts': 'Annual accounts',
  'annual-allowance-and-scheme-pays': 'Annual allowance and Scheme Pays',
  'bookkeeping-and-payroll': 'Bookkeeping and payroll',
  'bookkeeping-and-vat': 'Bookkeeping and VAT',
  'buying-a-practice': 'Buying a practice',
  'buying-or-selling-a-pharmacy': 'Buying or selling a pharmacy',
  'buying-or-selling-a-practice': 'Buying or selling a practice',
  'capital-gains-tax': 'Capital gains tax',
  'choosing-a-business-structure': 'Choosing a business structure',
  'commercial-property': 'Commercial property',
  'construction-and-cis': 'Construction and CIS',
  'expenses-and-deductions': 'Expenses and deductions',
  'expenses-and-mileage': 'Expenses and mileage',
  'gp-partner-tax': 'GP partner tax',
  'gp-practice-accounts': 'GP practice accounts',
  'hmrc-enquiry': 'HMRC enquiry',
  'incorporation-advice': 'Incorporation advice',
  'ir35-advice': 'IR35 advice',
  'ir35-review': 'IR35 review',
  'limited-company-set-up': 'Limited company set-up',
  'locum-gp-accounts': 'Locum GP accounts',
  'locum-income': 'Locum income',
  'locum-optometrist-tax-return': 'Locum optometrist tax return',
  'locum-pharmacist-tax-return': 'Locum pharmacist tax return',
  'locum-self-assessment': 'Locum Self Assessment',
  'management-accounts-and-forecasting': 'Management accounts and forecasting',
  'new-enquiry': 'New enquiry',
  'nhs-pension': 'NHS pension',
  'nhs-pension-and-annual-allowance': 'NHS pension and annual allowance',
  'nhs-pensions': 'NHS pensions',
  'opening-a-new-practice': 'Opening a new practice',
  'opening-a-practice': 'Opening a practice',
  other: 'Other',
  'partnership-agreement-review': 'Partnership agreement review',
  'partnership-tax-return': 'Partnership tax return',
  payroll: 'Payroll',
  'payroll-and-pensions': 'Payroll and pensions',
  'payslip-and-tax-code-review': 'Payslip and tax code review',
  'pharmacy-accounts': 'Pharmacy accounts',
  'planning-for-tax-payments': 'Planning for tax payments',
  'practice-accounts': 'Practice accounts',
  'private-practice-income': 'Private practice income',
  'private-practice-set-up': 'Private practice set-up',
  'property-development': 'Property development',
  'residential-lettings': 'Residential lettings',
  'retirement-planning': 'Retirement planning',
  'salaried-gp-tax-return': 'Salaried GP tax return',
  'self-assessment-tax-return': 'Self Assessment tax return',
  'self-employed-or-limited-company': 'Self-employed or limited company',
  'starting-a-business': 'Starting a business',
  'student-loan-repayments': 'Student loan repayments',
  'superannuation-certificates': 'Superannuation certificates',
  'tax-compliance': 'Tax compliance',
  'tax-planning': 'Tax planning',
  'tax-rebate-or-tax-code-review': 'Tax rebate or tax code review',
  'tax-returns-and-planning': 'Tax returns and planning',
  'type-1-annual-superannuation-certificate': 'Type 1 annual superannuation certificate',
  'type-2-pension-form': 'Type 2 pension form',
  vat: 'VAT',
  'vat-and-partial-exemption': 'VAT and partial exemption',
  'vat-and-private-income': 'VAT and private income',
  'vat-and-stock': 'VAT and stock',
  'vat-registration': 'VAT registration',
}

/** Sorted for a type-ahead picker; "Other" stays at the bottom. */
export const serviceOptions: Option[] = Object.entries(serviceLabels)
  .map(([value, label]) => ({ value, label }))
  .sort((a, b) => {
    if (a.value === 'other') return 1
    if (b.value === 'other') return -1
    return a.label.localeCompare(b.label)
  })

export function sectorLabel(value: string): string {
  return sectorOptions.find((option) => option.value === value)?.label ?? value
}

export function serviceLabel(value: string): string {
  return serviceLabels[value] ?? value
}

/** Keep a stored value selectable even when the catalog no longer lists it. */
export function withStored(options: Option[], stored: string | null | undefined): Option[] {
  if (!stored || options.some((option) => option.value === stored)) {
    return options
  }
  return [...options, { value: stored, label: stored }]
}
