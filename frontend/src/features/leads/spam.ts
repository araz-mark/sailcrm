/**
 * How a spam decision is explained on screen.
 *
 * Intake stores two separate facts: `spam_signals` (why the lead was filed
 * under the spam stage) and the reCAPTCHA verdict (`score`, `verified`,
 * `reason`, `hostname`). A lead can be flagged without any reCAPTCHA answer —
 * a filled honeypot needs no score — and a scored lead can be perfectly clean.
 * Keeping the wording here means the table badge and the drawer never disagree
 * about what a signal means.
 */

import type { FormSubmission } from '@/features/leads/types'

const signalLabels: Record<string, string> = {
  honeypot: 'Hidden anti-bot field was filled',
  'too-fast': 'Submitted faster than a person could read the form',
  'low-score': 'reCAPTCHA score below the threshold',
  'action-mismatch': 'reCAPTCHA token was minted for another form',
  rejected: 'reCAPTCHA refused the token',
}

const reasonLabels: Record<string, string> = {
  verified: 'Google accepted the token',
  'low-score': 'Scored below the threshold',
  'action-mismatch': 'Token minted for another form',
  'missing-score': 'Google answered without a score',
  'missing-token': 'No token reached the server',
  'not-configured': 'Verifier not configured',
  'verifier-unreachable': 'Google could not be reached',
  rejected: 'Google refused the token',
}

/** A signal slug as a sentence staff can act on. */
export function spamSignalLabel(signal: string): string {
  return signalLabels[signal] ?? signal
}

/** The stored reason slug as a sentence; Google error codes fall through as-is. */
export function recaptchaReasonLabel(reason: string | null): string {
  if (!reason) {
    return 'No verdict'
  }
  return reasonLabels[reason] ?? reason.replace(/,/g, ', ')
}

/**
 * Whether this enquiry was filed as spam.
 *
 * Two sources agree here: the stored signals, and the stage — a lead staff moved
 * into spam by hand is spam too, even though intake never flagged it.
 */
export function isSpamLead(submission: Pick<FormSubmission, 'spamSignals' | 'lead'>): boolean {
  return submission.spamSignals.length > 0 || submission.lead.stage === 'spam'
}

/** One-line evaluation of the verdict, for the score row. */
export function recaptchaVerdictLabel(verified: boolean | null): string {
  if (verified === null) {
    return 'Not scored'
  }
  return verified ? 'Genuine' : 'Flagged as spam'
}

/** Ant Design tag colour for the verdict, matching the label above. */
export function recaptchaVerdictColor(verified: boolean | null): string {
  if (verified === null) {
    return 'default'
  }
  return verified ? 'green' : 'red'
}
