import { Flex, Input, Typography } from 'antd'
import type { ReactNode } from 'react'
import { formatNational, splitPhone, toE164 } from '@/features/leads/phone'

interface LeadFieldProps {
  label: string
  required?: boolean
  hint?: ReactNode
  error?: string
  children: ReactNode
}

/** Label + control + helper/error line, shared by every editable field. */
export function LeadField({ label, required, hint, error, children }: LeadFieldProps) {
  return (
    <Flex vertical gap={4}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {label}
        {required ? <span aria-hidden="true"> *</span> : null}
      </Typography.Text>
      {children}
      {error ? (
        <Typography.Text type="danger" style={{ fontSize: 12 }}>
          {error}
        </Typography.Text>
      ) : hint ? (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {hint}
        </Typography.Text>
      ) : null}
    </Flex>
  )
}

interface LeadTextFieldProps {
  label: string
  value: string
  onChange: (value: string) => void
  required?: boolean
  disabled?: boolean
  error?: string
  hint?: ReactNode
  placeholder?: string
  textarea?: boolean
}

export function LeadTextField({
  label,
  value,
  onChange,
  required,
  disabled,
  error,
  hint,
  placeholder,
  textarea = false,
}: LeadTextFieldProps) {
  return (
    <LeadField label={label} required={required} error={error} hint={hint}>
      {textarea ? (
        <Input.TextArea
          value={value}
          onChange={(event) => onChange(event.target.value)}
          disabled={disabled}
          placeholder={placeholder}
          autoSize={{ minRows: 3, maxRows: 8 }}
          status={error ? 'error' : undefined}
        />
      ) : (
        <Input
          value={value}
          onChange={(event) => onChange(event.target.value)}
          disabled={disabled}
          placeholder={placeholder}
          status={error ? 'error' : undefined}
        />
      )}
    </LeadField>
  )
}

interface LeadPhoneFieldProps {
  label: string
  /** Stored value: E.164 once it could be parsed, otherwise the typed text. */
  value: string
  onChange: (value: string) => void
  disabled?: boolean
  error?: string
  placeholder?: string
}

/**
 * Phone input with the dialling code in its own block and the number grouped
 * the way UK numbers are written (`0208 532 9999`). Edits are handed back as
 * E.164, which is what the lead stores.
 */
export function LeadPhoneField({
  label,
  value,
  onChange,
  disabled,
  error,
  placeholder,
}: LeadPhoneFieldProps) {
  const { code, national } = splitPhone(value)

  const handleChange = (text: string) => {
    // A pasted full number is re-read rather than nested under the shown code.
    if (/^\s*(\+|00)/.test(text)) {
      const parsed = splitPhone(text)
      onChange(toE164(parsed.code, parsed.national) ?? '')
      return
    }
    onChange(toE164(code, text) ?? '')
  }

  return (
    <LeadField label={label} error={error}>
      <Input
        value={formatNational(national, code)}
        onChange={(event) => handleChange(event.target.value)}
        disabled={disabled}
        placeholder={placeholder}
        addonBefore={code || undefined}
        inputMode="tel"
        status={error ? 'error' : undefined}
      />
    </LeadField>
  )
}

interface LeadReadOnlyProps {
  label: string
  children: ReactNode
}

/** A fact captured by intake: shown where its neighbours are, but not an input. */
export function LeadReadOnly({ label, children }: LeadReadOnlyProps) {
  return (
    <LeadField label={label}>
      <Flex align="center" wrap gap={6} style={{ minHeight: 34 }}>
        {children}
      </Flex>
    </LeadField>
  )
}

interface LeadFactProps {
  label: string
  children: ReactNode
}

/**
 * A read-only fact whose value stacks, e.g. a date with "3 hours ago" beneath
 * it. Unlike `LeadReadOnly` the children keep their own layout, so multi-line
 * values (a time range, a warning) sit left-aligned instead of centred.
 */
export function LeadFact({ label, children }: LeadFactProps) {
  return (
    <Flex vertical gap={2} style={{ minHeight: 34 }}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {label}
      </Typography.Text>
      {children}
    </Flex>
  )
}
