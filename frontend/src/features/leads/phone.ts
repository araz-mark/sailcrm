/**
 * UK telephone display, split from the E.164 the lead stores.
 *
 * The API normalises every number it can parse to `+44…`, which is right for
 * the database and unreadable in a form. Staff read numbers the way the
 * customer says them, so the dialling code gets its own block and the rest is
 * grouped like a UK listing: `0208 532 9999`, `0798 003 9873`.
 */

const UK_COUNTRY_CODE = '+44'

function digitsOnly(value: string): string {
  return value.replace(/\D/g, '')
}

/**
 * Split a stored number into the dialling code and the national part.
 *
 * A value that carries another code keeps it, so a +353 lead is never
 * relabelled as British; a value we cannot read at all is shown as stored.
 */
export function splitPhone(value: string | null | undefined): { code: string; national: string } {
  const raw = (value ?? '').trim()
  if (!raw) {
    return { code: UK_COUNTRY_CODE, national: '' }
  }

  if (raw.startsWith('+')) {
    if (raw.startsWith(UK_COUNTRY_CODE)) {
      return { code: UK_COUNTRY_CODE, national: digitsOnly(raw.slice(UK_COUNTRY_CODE.length)) }
    }
    const code = /^\+\d{1,3}/.exec(raw)?.[0] ?? ''
    return { code, national: digitsOnly(raw.slice(code.length)) }
  }

  const digits = digitsOnly(raw)
  if (digits.startsWith('0044')) {
    return { code: UK_COUNTRY_CODE, national: digits.slice(4) }
  }
  // `44…` with no plus is the international form written short; a national
  // number starts with the trunk zero, so this cannot swallow one.
  if (digits.startsWith('44') && digits.length > 10) {
    return { code: UK_COUNTRY_CODE, national: digits.slice(2) }
  }
  if (digits.startsWith('0')) {
    return { code: UK_COUNTRY_CODE, national: digits.slice(1) }
  }
  if (digits.length === 10) {
    return { code: UK_COUNTRY_CODE, national: digits }
  }
  return { code: '', national: raw }
}

/**
 * `2085329999` → `0208 532 9999`.
 *
 * The trunk zero is put back for UK numbers because that is how the number is
 * dialled and how it is quoted; other countries keep their digits ungrouped
 * rather than guessed at.
 */
export function formatNational(national: string, code: string): string {
  const digits = digitsOnly(national)
  if (!digits) {
    return ''
  }
  if (code !== UK_COUNTRY_CODE) {
    return digits
  }
  const local = digits.startsWith('0') ? digits : `0${digits}`
  if (local.length <= 4) {
    return local
  }
  if (local.length <= 7) {
    return `${local.slice(0, 4)} ${local.slice(4)}`
  }
  return `${local.slice(0, 4)} ${local.slice(4, 7)} ${local.slice(7)}`
}

/** Back to what the API stores: the dialling code plus digits, without the trunk zero. */
export function toE164(code: string, national: string): string | null {
  const digits = digitsOnly(national).replace(/^0+/, '')
  if (!digits) {
    return null
  }
  return code ? `${code}${digits}` : digits
}

/**
 * One-line reading of a stored number for a table cell.
 *
 * A landline is quoted the way it is dialled at home (`0208 539 9999`); a UK
 * mobile keeps the country code (`+44 798 003 9873`) because staff often ring
 * those back from abroad. Codes other than +44 stay attached to their digits.
 */
export function formatPhoneDisplay(value: string | null | undefined): string {
  const raw = (value ?? '').trim()
  if (!raw) {
    return ''
  }
  const { code, national } = splitPhone(raw)
  const digits = digitsOnly(national)
  if (!digits) {
    return raw
  }
  if (code !== UK_COUNTRY_CODE) {
    return code ? `${code} ${digits}` : digits
  }
  // The national part of a mobile starts with 7 and has ten digits; grouping
  // it 3-3-4 matches how it is read out once the trunk zero is dropped.
  if (digits.startsWith('7') && digits.length === 10) {
    return `${UK_COUNTRY_CODE} ${digits.slice(0, 3)} ${digits.slice(3, 6)} ${digits.slice(6)}`
  }
  return formatNational(digits, code)
}
