import { Tag } from 'antd'

export type StatusKey =
  | 'active'
  | 'inactive'
  | 'paused'
  | 'draft'
  | 'published'
  | 'scheduled'
  | 'error'
  | 'new'
  | 'contacted'
  | 'qualified'
  | 'customer'
  | 'won'
  | 'lost'
  | 'cold_lead'
  | 'spam'
  | 'open'
  | 'pending'
  | 'closed'
  | 'connected'
  | 'disconnected'
  | 'sent'
  | 'accepted'
  | 'declined'
  | 'expired'
  | 'paid'
  | 'overdue'
  | 'void'
  | 'ready'
  | 'generating'
  | 'booked'
  | 'cancelled'
  | 'rescheduled'
  | 'failed'

interface StatusMeta {
  label: string
  color: string
}

const statusMeta: Record<StatusKey, StatusMeta> = {
  active: { label: 'Active', color: 'success' },
  inactive: { label: 'Inactive', color: 'default' },
  paused: { label: 'Paused', color: 'warning' },
  draft: { label: 'Draft', color: 'default' },
  published: { label: 'Published', color: 'success' },
  scheduled: { label: 'Scheduled', color: 'processing' },
  error: { label: 'Error', color: 'error' },
  new: { label: 'New', color: 'blue' },
  contacted: { label: 'Contacted', color: 'cyan' },
  qualified: { label: 'Qualified', color: 'geekblue' },
  customer: { label: 'Customer', color: 'success' },
  won: { label: 'Won', color: 'success' },
  lost: { label: 'Lost', color: 'error' },
  cold_lead: { label: 'Cold lead', color: 'gold' },
  spam: { label: 'Spam', color: 'volcano' },
  open: { label: 'Open', color: 'processing' },
  pending: { label: 'Pending', color: 'warning' },
  closed: { label: 'Closed', color: 'default' },
  connected: { label: 'Connected', color: 'success' },
  disconnected: { label: 'Disconnected', color: 'default' },
  sent: { label: 'Sent', color: 'processing' },
  accepted: { label: 'Accepted', color: 'success' },
  declined: { label: 'Declined', color: 'error' },
  expired: { label: 'Expired', color: 'default' },
  paid: { label: 'Paid', color: 'success' },
  overdue: { label: 'Overdue', color: 'error' },
  void: { label: 'Void', color: 'default' },
  ready: { label: 'Ready', color: 'success' },
  generating: { label: 'Generating', color: 'processing' },
  booked: { label: 'Booked', color: 'success' },
  cancelled: { label: 'Cancelled', color: 'error' },
  rescheduled: { label: 'Rescheduled', color: 'processing' },
  failed: { label: 'Failed', color: 'error' },
}

interface StatusTagProps {
  status: StatusKey | (string & {})
  /** Display text when the label lives in data, e.g. a stage renamed in Settings. */
  label?: string
}

/** Single place where a domain status becomes a colour. */
export function StatusTag({ status, label }: StatusTagProps) {
  const meta = statusMeta[status as StatusKey] ?? { label: status, color: 'default' }

  return <Tag color={meta.color}>{label ?? meta.label}</Tag>
}
