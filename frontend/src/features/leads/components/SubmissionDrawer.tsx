import {
  App as AntApp,
  Alert,
  Button,
  Col,
  Drawer,
  Flex,
  Row,
  Select,
  Skeleton,
  Tag,
  Typography,
  theme,
} from 'antd'
import { useMemo, useState } from 'react'
import { MeetingSection } from '@/features/leads/components/MeetingSection'
import { serviceLabel, serviceOptions, sectorOptions, withStored } from '@/features/leads/catalog'
import {
  LeadField,
  LeadPhoneField,
  LeadReadOnly,
  LeadTextField,
} from '@/features/leads/components/LeadField'
import { LeadPipelineControls } from '@/features/leads/components/LeadPipelineControls'
import { LeadSection } from '@/features/leads/components/LeadSection'
import { SpamTag } from '@/features/leads/components/SpamTag'
import { StaffMultiSelect, StaffSelect } from '@/features/leads/components/StaffPicker'
import { TrackingSection } from '@/features/leads/components/TrackingSection'
import { useActiveStaff, useSubmission, useUpdateLead } from '@/features/leads/hooks'
import {
  isSpamLead,
  recaptchaReasonLabel,
  recaptchaVerdictColor,
  recaptchaVerdictLabel,
  spamSignalLabel,
} from '@/features/leads/spam'
import { formKeyLabel, formKeys } from '@/features/leads/types'
import type { FollowupLead, FormSubmissionDetail, LeadPatch } from '@/features/leads/types'
import { StageTag } from '@/features/stages/components/StageTag'
import { getErrorMessage } from '@/lib/api/errors'
import { formatDateTime } from '@/lib/utils/format'
import { useAuthStore } from '@/store/authStore'

const MIN_FILL_MS = 1200
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const gutter: [number, number] = [16, 12]

const formKeyOptions = formKeys.map((value) => ({ value, label: formKeyLabel(value) }))

const dash = (value: string | null | undefined) => (value?.trim() ? value : '—')

/**
 * One line for the client block: `Manchester, England, GB`.
 *
 * This is the city the visitor's IP resolved to at submit time, kept separate
 * from the address staff may type on the lead below. "Not resolved" is a
 * normal outcome (private address, provider quota, proxy stripped its
 * headers), so it reads as such rather than as missing data.
 */
const clientLocation = (submission: FormSubmissionDetail): string => {
  const parts = [
    submission.clientCity,
    submission.clientRegion,
    submission.clientCountryCode,
  ].filter(Boolean)
  return parts.length > 0 ? parts.join(', ') : 'Not resolved'
}

interface SubmissionDrawerProps {
  submissionId: string | null
  onClose: () => void
  /**
   * The row the dashboard already holds (`GET /dashboard/followups`).
   *
   * Every field the drawer renders is in that payload, so passing it here is
   * what makes a row open with no request at all: the detail query is left
   * idle instead of read on mount.
   */
  prefetched?: FollowupLead | null
  /**
   * Fires after a write with what the server stored. The dashboard uses it to
   * replace the row it is holding, so the pipeline controls it rendered from
   * that row do not snap back to their pre-edit values.
   */
  onSaved?: (submission: FormSubmissionDetail) => void
}

/**
 * The editable fields of one lead, local to the drawer until Save.
 *
 * Pipeline controls (stage, priority, open status, follow-up, tags) keep
 * saving on change; everything below them is a form so a half-typed phone
 * number never reaches the API.
 */
interface LeadDraft {
  firstName: string
  lastName: string
  email: string
  telephone: string
  role: string
  businessName: string
  streetAddress: string
  city: string
  postalCode: string
  message: string
  owner: string | null
  followers: string[]
  sector: string | null
  services: string[]
  formKey: string
}

function toDraft(submission: FormSubmissionDetail): LeadDraft {
  return {
    firstName: submission.firstName,
    lastName: submission.lastName,
    email: submission.email,
    telephone: submission.telephone ?? submission.telephoneRaw ?? '',
    role: submission.lead.role ?? '',
    // The site asks for a "Practice name"; it is the same idea as the lead's
    // business name, so it seeds the field rather than being shown twice.
    businessName: submission.lead.businessName ?? submission.practiceName ?? '',
    streetAddress: submission.lead.streetAddress ?? '',
    city: submission.lead.city ?? '',
    postalCode: submission.lead.postalCode ?? '',
    message: submission.message ?? '',
    owner: submission.lead.owner,
    followers: submission.lead.followers,
    sector: submission.sector,
    services: submission.services,
    formKey: submission.formKey,
  }
}

function sameSet(a: string[], b: string[]): boolean {
  if (a.length !== b.length) {
    return false
  }
  const left = [...a].sort()
  const right = [...b].sort()
  return left.every((value, index) => value === right[index])
}

/** Only the fields that actually changed, keyed the way the API expects. */
function buildPatch(draft: LeadDraft, baseline: LeadDraft): LeadPatch {
  const patch: LeadPatch = {}

  if (draft.firstName.trim() !== baseline.firstName) patch.firstName = draft.firstName.trim()
  if (draft.lastName.trim() !== baseline.lastName) patch.lastName = draft.lastName.trim()
  if (draft.email.trim() !== baseline.email) patch.email = draft.email.trim()
  if (draft.telephone.trim() !== baseline.telephone) {
    patch.telephone = draft.telephone.trim() || null
  }
  if (draft.role.trim() !== baseline.role) patch.role = draft.role.trim() || null
  if (draft.businessName.trim() !== baseline.businessName) {
    patch.businessName = draft.businessName.trim() || null
  }
  if (draft.streetAddress.trim() !== baseline.streetAddress) {
    patch.streetAddress = draft.streetAddress.trim() || null
  }
  if (draft.city.trim() !== baseline.city) patch.city = draft.city.trim() || null
  if (draft.postalCode.trim() !== baseline.postalCode) {
    patch.postalCode = draft.postalCode.trim() || null
  }
  if (draft.message.trim() !== baseline.message) patch.message = draft.message.trim() || null

  if (draft.owner !== baseline.owner) patch.owner = draft.owner
  if (!sameSet(draft.followers, baseline.followers)) patch.followers = draft.followers

  if (draft.sector !== baseline.sector) patch.sector = draft.sector
  if (!sameSet(draft.services, baseline.services)) patch.services = draft.services
  if (draft.formKey !== baseline.formKey) patch.formKey = draft.formKey

  return patch
}

export function SubmissionDrawer({
  submissionId,
  onClose,
  prefetched,
  onSaved,
}: SubmissionDrawerProps) {
  // Only trust the payload for the row it describes: the drawer outlives a
  // close, and the leads page opens rows the queue never held.
  const ready = prefetched && prefetched.id === submissionId ? prefetched : null
  const detailQuery = useSubmission(submissionId, { live: !ready })
  const submission = ready ?? detailQuery.data

  return (
    <Drawer
      open={Boolean(submissionId)}
      onClose={onClose}
      width={760}
      destroyOnHidden
      styles={{ body: { padding: 0 } }}
      title={
        submission ? (
          <Flex align="center" gap={10} wrap>
            <Typography.Text strong style={{ fontSize: 15 }}>
              {submission.firstName} {submission.lastName}
            </Typography.Text>
            {submission.lead.stage ? <StageTag slug={submission.lead.stage} /> : null}
            {isSpamLead(submission) ? <SpamTag signals={submission.spamSignals} /> : null}
          </Flex>
        ) : (
          'Submission'
        )
      }
    >
      {!ready && detailQuery.isLoading ? (
        <div style={{ padding: 24 }}>
          <Skeleton active paragraph={{ rows: 10 }} />
        </div>
      ) : null}

      {!ready && detailQuery.isError ? (
        <div style={{ padding: 24 }}>
          <Alert type="error" showIcon message="Could not load this submission." />
        </div>
      ) : null}

      {submission ? (
        <LeadEditor
          key={submission.id}
          submission={submission}
          live={!ready}
          queue={ready}
          onSaved={onSaved}
        />
      ) : null}
    </Drawer>
  )
}

interface LeadEditorProps {
  submission: FormSubmissionDetail
  /** True when this drawer fetched the submission, false when it arrived with it. */
  live: boolean
  /** The queue row, when there is one: it carries the booking and the attribution. */
  queue: FollowupLead | null
  /** Called with the server's copy after a write. */
  onSaved?: (submission: FormSubmissionDetail) => void
}

/**
 * The editable body of one lead, local to the drawer until Save.
 *
 * Pipeline controls (stage, priority, open status, follow-up, tags) keep
 * saving on change; everything below them is a form so a half-typed phone
 * number never reaches the API. Mounted per submission id, so changing lead
 * re-seeds the draft rather than an effect reconciling it later.
 *
 * `queue` is the dashboard's row for this lead. When it is present the meeting
 * and the tracking below come from it — the drawer renders them without a
 * request and falls back to reading them only on the leads page.
 */
function LeadEditor({ submission, live, queue, onSaved }: LeadEditorProps) {
  const { token } = theme.useToken()
  const { message } = AntApp.useApp()
  const role = useAuthStore((state) => state.user?.role)
  const canEdit = role === 'admin' || role === 'editor'

  // The drawer already owns this cache entry; the editor reads it after a save
  // to show what the server stored instead of what was typed. `live` is false
  // for a queue row, which leaves it idle until that save.
  const detailQuery = useSubmission(submission.id, { live })
  const updateMutation = useUpdateLead()
  const staffQuery = useActiveStaff(canEdit)
  const staff = staffQuery.data?.items ?? []

  const [draft, setDraft] = useState<LeadDraft>(() => toDraft(submission))
  const [baseline, setBaseline] = useState<LeadDraft>(() => toDraft(submission))
  const [attempted, setAttempted] = useState(false)

  const patch = buildPatch(draft, baseline)
  const dirty = Object.keys(patch).length > 0

  const errors = {
    firstName: !draft.firstName.trim() ? 'First name is required' : undefined,
    lastName: !draft.lastName.trim() ? 'Last name is required' : undefined,
    email: !EMAIL_RE.test(draft.email.trim()) ? 'Enter a valid email address' : undefined,
  }
  const invalid = Boolean(errors.firstName || errors.lastName || errors.email)

  const serviceChoices = useMemo(() => {
    const known = new Set(serviceOptions.map((option) => option.value))
    const extra = draft.services
      .filter((value) => !known.has(value))
      .map((value) => ({ value, label: serviceLabel(value) }))
    return [...serviceOptions, ...extra]
  }, [draft.services])

  const handleField = <K extends keyof LeadDraft>(key: K, value: LeadDraft[K]) => {
    setDraft((current) => ({ ...current, [key]: value }))
  }

  const handlePipelineChange = async (next: LeadPatch) => {
    if (!canEdit || !submission.lead.id) {
      return
    }
    try {
      await updateMutation.mutateAsync({ leadId: submission.lead.id, patch: next })
      // A queue-backed drawer holds a snapshot nothing refetches for it, so the
      // write is read back; on the leads page the invalidation already does.
      if (!live) {
        const fresh = await detailQuery.refetch()
        if (fresh.data) {
          onSaved?.(fresh.data)
        }
      }
      message.success('Lead updated')
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleSave = async () => {
    if (!canEdit || !submission.lead.id) {
      return
    }
    setAttempted(true)
    if (invalid || !dirty) {
      return
    }
    try {
      await updateMutation.mutateAsync({ leadId: submission.lead.id, patch })
      // Re-read so the form shows what the server stored (a normalised phone
      // number, trimmed values) instead of what was typed.
      const fresh = await detailQuery.refetch()
      const next = fresh.data ? toDraft(fresh.data) : draft
      setDraft(next)
      setBaseline(next)
      setAttempted(false)
      if (fresh.data) {
        onSaved?.(fresh.data)
      }
      message.success('Lead saved')
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleReset = () => {
    const next = toDraft(submission)
    setDraft(next)
    setBaseline(next)
    setAttempted(false)
  }

  const milestones = [
    submission.lead.wonAt ? `Won ${formatDateTime(submission.lead.wonAt)}` : null,
    submission.lead.coldLeadAt ? `Cold lead ${formatDateTime(submission.lead.coldLeadAt)}` : null,
    submission.lead.closedAt ? `Closed ${formatDateTime(submission.lead.closedAt)}` : null,
  ].filter((value): value is string => Boolean(value))

  return (
    <Flex vertical style={{ height: '100%' }}>
      <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: 24 }}>
        <Flex vertical gap={24}>
          {isSpamLead(submission) ? (
            <Alert
              type="warning"
              showIcon
              message="Filed as spam"
              description={
                <Flex vertical gap={4} style={{ fontSize: 12 }}>
                  {submission.spamSignals.length > 0 ? (
                    <ul style={{ margin: 0, paddingInlineStart: 18 }}>
                      {submission.spamSignals.map((signal) => (
                        <li key={signal}>{spamSignalLabel(signal)}</li>
                      ))}
                    </ul>
                  ) : (
                    <span>The lead sits in the spam stage; intake did not flag it.</span>
                  )}
                  <span>
                    The enquiry was still saved and can be replied to, so a false positive never
                    costs you the lead.
                  </span>
                </Flex>
              }
            />
          ) : null}

          {!canEdit ? (
            <Alert
              type="info"
              showIcon
              message="View-only access"
              description="Only administrators and editors can change a lead."
            />
          ) : null}

          <div>
            <LeadPipelineControls
              lead={submission.lead}
              saving={!canEdit || !submission.lead.id || updateMutation.isPending}
              onChange={handlePipelineChange}
            />
            {milestones.length > 0 ? (
              <Typography.Text
                type="secondary"
                style={{ fontSize: 12, marginTop: 8, display: 'block' }}
              >
                {milestones.join(' · ')}
              </Typography.Text>
            ) : null}
          </div>

          <MeetingSection
            leadId={submission.lead.id}
            appointments={queue?.bookings}
            booking={queue?.booking}
          />

          <LeadSection title="General">
            <Row gutter={gutter}>
              <Col xs={24} sm={12}>
                <LeadTextField
                  label="First name"
                  required
                  value={draft.firstName}
                  onChange={(value) => handleField('firstName', value)}
                  disabled={!canEdit}
                  error={attempted ? errors.firstName : undefined}
                />
              </Col>
              <Col xs={24} sm={12}>
                <LeadTextField
                  label="Last name"
                  required
                  value={draft.lastName}
                  onChange={(value) => handleField('lastName', value)}
                  disabled={!canEdit}
                  error={attempted ? errors.lastName : undefined}
                />
              </Col>
              <Col xs={24} sm={12}>
                <LeadTextField
                  label="Email"
                  required
                  value={draft.email}
                  onChange={(value) => handleField('email', value)}
                  disabled={!canEdit}
                  error={attempted ? errors.email : undefined}
                />
              </Col>
              <Col xs={24} sm={12}>
                <LeadPhoneField
                  label="Phone"
                  value={draft.telephone}
                  onChange={(value) => handleField('telephone', value)}
                  disabled={!canEdit}
                  placeholder="0208 532 9999"
                />
              </Col>
              <Col xs={24} sm={12}>
                <LeadTextField
                  label="Role"
                  value={draft.role}
                  onChange={(value) => handleField('role', value)}
                  disabled={!canEdit}
                  placeholder="e.g. GP partner"
                />
              </Col>
              <Col xs={24} sm={12}>
                <LeadTextField
                  label="Business name"
                  value={draft.businessName}
                  onChange={(value) => handleField('businessName', value)}
                  disabled={!canEdit}
                />
              </Col>
              <Col span={24}>
                <LeadTextField
                  label="Address"
                  value={draft.streetAddress}
                  onChange={(value) => handleField('streetAddress', value)}
                  disabled={!canEdit}
                />
              </Col>
              <Col xs={24} sm={12}>
                <LeadTextField
                  label="City"
                  value={draft.city}
                  onChange={(value) => handleField('city', value)}
                  disabled={!canEdit}
                />
              </Col>
              <Col xs={24} sm={12}>
                <LeadTextField
                  label="Postal code"
                  value={draft.postalCode}
                  onChange={(value) => handleField('postalCode', value)}
                  disabled={!canEdit}
                />
              </Col>
              <Col span={24}>
                <LeadTextField
                  label="Message"
                  value={draft.message}
                  onChange={(value) => handleField('message', value)}
                  disabled={!canEdit}
                  textarea
                />
              </Col>
            </Row>
          </LeadSection>

          <LeadSection title="Ownership">
            <Row gutter={gutter}>
              <Col xs={24} sm={12}>
                <LeadField label="Owner">
                  <StaffSelect
                    value={draft.owner}
                    users={staff}
                    loading={staffQuery.isLoading}
                    disabled={!canEdit}
                    onChange={(value) => handleField('owner', value)}
                  />
                </LeadField>
              </Col>
              <Col xs={24} sm={12}>
                <LeadField label="Followers">
                  <StaffMultiSelect
                    value={draft.followers}
                    users={staff}
                    loading={staffQuery.isLoading}
                    disabled={!canEdit}
                    onChange={(value) => handleField('followers', value)}
                  />
                </LeadField>
              </Col>
            </Row>
          </LeadSection>

          <LeadSection title="Lead info">
            <Row gutter={gutter}>
              <Col xs={24} sm={8}>
                <LeadField label="Sector">
                  <Select<string>
                    allowClear
                    showSearch
                    optionFilterProp="label"
                    placeholder="Not set"
                    value={draft.sector ?? undefined}
                    options={withStored(sectorOptions, draft.sector)}
                    onChange={(value) => handleField('sector', value ?? null)}
                    disabled={!canEdit}
                    style={{ width: '100%' }}
                    aria-label="Lead sector"
                  />
                </LeadField>
              </Col>
              <Col xs={24} sm={10}>
                <LeadField label="Services">
                  <Select<string[]>
                    mode="multiple"
                    allowClear
                    showSearch
                    optionFilterProp="label"
                    placeholder="Not set"
                    value={draft.services}
                    options={serviceChoices}
                    onChange={(value) => handleField('services', value)}
                    disabled={!canEdit}
                    style={{ width: '100%' }}
                    maxTagCount="responsive"
                    aria-label="Lead services"
                  />
                </LeadField>
              </Col>
              <Col xs={24} sm={6}>
                <LeadField label="Form">
                  <Select<string>
                    value={draft.formKey}
                    options={withStored(formKeyOptions, draft.formKey)}
                    onChange={(value) => handleField('formKey', value)}
                    disabled={!canEdit}
                    style={{ width: '100%' }}
                    aria-label="Enquiry form"
                  />
                </LeadField>
              </Col>
            </Row>
          </LeadSection>

          <TrackingSection submission={submission} tracking={queue?.tracking} />

          <LeadSection title="Extra info" collapsible>
            <Row gutter={gutter}>
              <Col xs={24} sm={12}>
                <LeadReadOnly label="reCAPTCHA score">
                  <Typography.Text strong style={{ fontSize: 16 }}>
                    {submission.recaptchaScore === null
                      ? '—'
                      : submission.recaptchaScore.toFixed(1)}
                  </Typography.Text>
                  <Tag
                    color={recaptchaVerdictColor(submission.recaptchaVerified)}
                    style={{ marginInlineEnd: 0 }}
                  >
                    {recaptchaVerdictLabel(submission.recaptchaVerified)}
                  </Tag>
                </LeadReadOnly>
              </Col>
              <Col xs={24} sm={12}>
                <LeadReadOnly label="reCAPTCHA verdict">
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {recaptchaReasonLabel(submission.recaptchaReason)}
                  </Typography.Text>
                </LeadReadOnly>
              </Col>
              <Col xs={24} sm={12}>
                <LeadReadOnly label="Google hostname">
                  <Typography.Text>{dash(submission.recaptchaHostname)}</Typography.Text>
                </LeadReadOnly>
              </Col>
              <Col xs={24} sm={12}>
                <LeadReadOnly label="Spam signals">
                  {submission.spamSignals.length > 0 ? (
                    <Flex gap={4} wrap>
                      {submission.spamSignals.map((signal) => (
                        <Tag key={signal} color="red" style={{ marginInlineEnd: 0 }}>
                          {spamSignalLabel(signal)}
                        </Tag>
                      ))}
                    </Flex>
                  ) : (
                    <Typography.Text type="secondary">Not flagged</Typography.Text>
                  )}
                </LeadReadOnly>
              </Col>
              <Col xs={24} sm={12}>
                <LeadReadOnly label="Time on form">
                  <Typography.Text type="secondary">
                    {submission.submittedInMs === null
                      ? '—'
                      : submission.submittedInMs < MIN_FILL_MS
                        ? `${submission.submittedInMs} ms — below the ${MIN_FILL_MS} ms bot threshold`
                        : `${(submission.submittedInMs / 1000).toFixed(1)} s`}
                  </Typography.Text>
                </LeadReadOnly>
              </Col>
              <Col xs={24} sm={12}>
                <LeadReadOnly label="Idempotency key">
                  <Typography.Text code copyable={Boolean(submission.idempotencyKey)}>
                    {submission.idempotencyKey ?? '—'}
                  </Typography.Text>
                </LeadReadOnly>
              </Col>
              <Col span={24}>
                <LeadReadOnly label="Client">
                  <Flex vertical gap={2}>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      Location: {clientLocation(submission)}
                    </Typography.Text>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      IP hash: {dash(submission.clientIpHash)}
                    </Typography.Text>
                    <Typography.Text
                      type="secondary"
                      style={{ fontSize: 12, wordBreak: 'break-word' }}
                    >
                      {submission.userAgent ?? 'No user agent'}
                    </Typography.Text>
                  </Flex>
                </LeadReadOnly>
              </Col>
            </Row>
          </LeadSection>
        </Flex>
      </div>

      <Flex
        justify="space-between"
        align="center"
        gap={12}
        wrap
        style={{
          padding: '12px 24px',
          borderTop: `1px solid ${token.colorBorderSecondary}`,
          background: token.colorBgElevated,
        }}
      >
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {!canEdit
            ? 'View-only access'
            : dirty
              ? 'You have unsaved changes'
              : 'Everything is saved'}
        </Typography.Text>
        {canEdit ? (
          <Flex gap={8}>
            <Button onClick={handleReset} disabled={!dirty || updateMutation.isPending}>
              Reset
            </Button>
            <Button
              type="primary"
              loading={updateMutation.isPending}
              onClick={handleSave}
              disabled={!dirty}
            >
              Save changes
            </Button>
          </Flex>
        ) : null}
      </Flex>
    </Flex>
  )
}
