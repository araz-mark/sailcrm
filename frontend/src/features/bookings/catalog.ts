import type { Option } from '@/features/leads/catalog'
import { sectorLabel as intakeSectorLabel } from '@/features/leads/catalog'

/**
 * Labels for the booking vocabulary.
 *
 * The slugs belong to the backend — `backend/services/booking/src/domain/
 * booking.json` for professions and `refs.MEETING_METHODS` for the methods —
 * and the CRM only names them, exactly as `features/leads/catalog.ts` names the
 * intake services. A slug this file has not learned yet renders as itself, so a
 * profession added to the wizard is readable before the CRM is redeployed.
 */

/** `bookings.meeting_method`, in the order the wizard offers them. */
export const meetingMethodOptions: Option[] = [
  { value: 'phone', label: 'Phone call' },
  { value: 'teams', label: 'Microsoft Teams' },
  { value: 'zoom', label: 'Zoom meeting' },
]

export function meetingMethodLabel(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  return meetingMethodOptions.find((option) => option.value === value)?.label ?? value
}

/** `bookings.status`. */
export const bookingStatusOptions: Option[] = [
  { value: 'booked', label: 'Booked' },
  { value: 'cancelled', label: 'Cancelled' },
  { value: 'rescheduled', label: 'Rescheduled' },
  { value: 'failed', label: 'Failed' },
]

export function bookingStatusLabel(value: string): string {
  return bookingStatusOptions.find((option) => option.value === value)?.label ?? value
}

/** `bookings.source`: how the appointment entered the diary. */
export const bookingSourceOptions: Option[] = [
  { value: 'website', label: 'Website' },
  { value: 'calendly_sync', label: 'Calendly' },
]

export function bookingSourceLabel(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  return bookingSourceOptions.find((option) => option.value === value)?.label ?? value
}

/** `bookings.cancelled_by`: who ended the appointment. */
export function cancelledByLabel(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  if (value === 'invitee') {
    return 'Cancelled by the visitor'
  }
  if (value === 'host') {
    return 'Cancelled in Calendly'
  }
  if (value === 'staff') {
    return 'Cancelled by staff'
  }
  return value
}

/** Every profession the wizard offers; a retired slug falls back to itself. */
export const professionOptions: Option[] = [
  { value: 'gp-partner', label: 'GP Partner' },
  { value: 'gp-practice', label: 'GP Practice' },
  { value: 'salaried-gp', label: 'Salaried GP' },
  { value: 'locum-gp', label: 'Locum GP' },
  { value: 'nhs-consultant', label: 'NHS Consultant' },
  { value: 'private-consultant', label: 'Private Consultant' },
  { value: 'hospital-doctor', label: 'Hospital Doctor (SAS)' },
  { value: 'hospital-locum', label: 'Hospital Locum Doctor' },
  { value: 'trainee-doctor', label: 'Medical Registrar' },
  { value: 'pcn', label: 'Primary Care Network' },
  { value: 'other-medical', label: 'Other Medical Professional' },
  { value: 'dental-practice', label: 'Dental Practice' },
  { value: 'dental-associate', label: 'Dental Associate' },
  { value: 'salaried-dentist', label: 'Salaried Dentist' },
  { value: 'locum-dentist', label: 'Locum Dentist' },
  { value: 'dental-hygienist', label: 'Dental Hygienist' },
  { value: 'dental-group', label: 'Dental Group' },
  { value: 'opticians-practice', label: 'Opticians Practice' },
  { value: 'locum-optometrist', label: 'Locum Optometrist' },
  { value: 'pharmacy', label: 'Pharmacy' },
  { value: 'locum-pharmacist', label: 'Locum Pharmacist' },
  { value: 'small-business', label: 'Small and Growing Business' },
  { value: 'property-business', label: 'Property Business' },
  { value: 'other', label: 'Not listed' },
]

export function professionLabel(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  return professionOptions.find((option) => option.value === value)?.label ?? value
}

/**
 * The sector the booking was filed under.
 *
 * The booking catalogue names the SME group `sme` while intake uses
 * `small-business`, so the two are joined here rather than in every caller.
 */
export function bookingSectorLabel(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  if (value === 'sme') {
    return 'SME'
  }
  return intakeSectorLabel(value)
}

/**
 * A qualification tag as staff read it: `ready_to_proceed` → "Ready to
 * proceed". The rules live on the backend, so any tag it invents is readable
 * without a frontend change.
 */
export function qualificationTagLabel(tag: string): string {
  const words = tag.replace(/[_-]+/g, ' ').trim()
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : tag
}
