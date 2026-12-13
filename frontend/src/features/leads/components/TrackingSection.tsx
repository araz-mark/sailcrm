import { Col, Flex, Row, Tag, Typography } from 'antd'
import { LeadFact, LeadReadOnly } from '@/features/leads/components/LeadField'
import { LeadSection } from '@/features/leads/components/LeadSection'
import type { FormSubmissionDetail, LeadTracking, MarketingTouch } from '@/features/leads/types'
import { formKeyLabel } from '@/features/leads/types'
import { formatDateTime, formatRelative } from '@/lib/utils/format'

const gutter: [number, number] = [16, 12]

/** Prefix a bare host so a stored website still renders as a working link. */
function normaliseUrl(value: string): string {
  const trimmed = value.trim()
  if (!trimmed || /^https?:\/\//i.test(trimmed)) {
    return trimmed
  }
  return `https://${trimmed}`
}

/** A fact captured at intake: a bare value, linked when it is a URL. */
function CapturedLink({ value }: { value: string | null | undefined }) {
  if (!value?.trim()) {
    return (
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        —
      </Typography.Text>
    )
  }
  return (
    <Typography.Link
      href={normaliseUrl(value)}
      target="_blank"
      rel="noreferrer noopener"
      style={{ wordBreak: 'break-all' }}
    >
      {value}
    </Typography.Link>
  )
}

/** `google / cpc / gout-quote` — whichever parts the touch actually carries. */
function utmLine(touch: MarketingTouch): string {
  return [touch.utmSource, touch.utmMedium, touch.utmCampaign].filter(Boolean).join(' / ')
}

/**
 * One marketing touch: where the visitor came from and what they clicked.
 *
 * Every field is optional because a first or last touch is written only when
 * the visitor accepted analytics; a lead without one is a normal lead, not a
 * gap in the data.
 */
function TouchBlock({ label, touch }: { label: string; touch: MarketingTouch }) {
  const clickId = touch.gclid
    ? `gclid ${touch.gclid}`
    : touch.fbclid
      ? `fbclid ${touch.fbclid}`
      : null
  const utm = utmLine(touch)

  return (
    <Flex vertical gap={10} style={{ width: '100%' }}>
      <Flex align="center" gap={8} wrap>
        <Typography.Text strong style={{ fontSize: 13 }}>
          {label}
        </Typography.Text>
        {touch.channel ? <Tag style={{ marginInlineEnd: 0 }}>{touch.channel}</Tag> : null}
      </Flex>
      <Row gutter={gutter}>
        <Col xs={24} sm={12}>
          <LeadFact label="Source">
            <Typography.Text>{touch.source ?? '—'}</Typography.Text>
          </LeadFact>
        </Col>
        <Col xs={24} sm={12}>
          <LeadFact label="UTM">
            <Typography.Text>{utm || '—'}</Typography.Text>
          </LeadFact>
        </Col>
        <Col xs={24} sm={12}>
          <LeadFact label="Click id">
            <Typography.Text style={{ fontSize: 12 }}>{clickId ?? '—'}</Typography.Text>
          </LeadFact>
        </Col>
        <Col xs={24} sm={12}>
          <LeadFact label="When">
            <Typography.Text>
              {touch.occurredAt ? formatDateTime(touch.occurredAt) : '—'}
            </Typography.Text>
            {touch.occurredAt ? (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {formatRelative(touch.occurredAt)}
              </Typography.Text>
            ) : null}
          </LeadFact>
        </Col>
        <Col span={24}>
          <LeadFact label="Landing page">
            <Typography.Link
              href={touch.landingUrl ? normaliseUrl(touch.landingUrl) : undefined}
              target="_blank"
              rel="noreferrer noopener"
              style={{ wordBreak: 'break-all' }}
            >
              {touch.landingUrl ?? '—'}
            </Typography.Link>
          </LeadFact>
        </Col>
      </Row>
    </Flex>
  )
}

interface TrackingSectionProps {
  submission: FormSubmissionDetail
  /**
   * Attribution from the dashboard's cached payload. Omitted when the drawer
   * read the submission itself (the leads page), where only intake's own
   * columns are known.
   */
  tracking?: LeadTracking
}

/**
 * How the enquiry arrived, captured at intake and — when the visitor accepted
 * analytics — joined to the campaign evidence tracking recorded.
 *
 * On the dashboard the whole block arrives with the row, so nothing here costs
 * a request; the first and last touch are shown as their own blocks because
 * "what brought them in" and "what they clicked last" are different answers.
 */
export function TrackingSection({ submission, tracking }: TrackingSectionProps) {
  const hasTouch = Boolean(tracking?.firstTouch || tracking?.lastTouch)

  return (
    <LeadSection
      title="Tracking"
      description="How the enquiry arrived, captured at intake. Shown for reference only."
      collapsible
      defaultOpen={hasTouch}
    >
      <Flex vertical gap={16}>
        <Row gutter={gutter}>
          <Col xs={24} sm={12}>
            <LeadReadOnly label="Website">
              <CapturedLink value={tracking?.website ?? submission.lead.website} />
            </LeadReadOnly>
          </Col>
          <Col xs={24} sm={12}>
            <LeadReadOnly label="Form">
              <Typography.Text>
                {formKeyLabel(tracking?.formKey ?? submission.formKey)}
              </Typography.Text>
            </LeadReadOnly>
          </Col>
          <Col xs={24} sm={12}>
            <LeadReadOnly label="Source page">
              <Typography.Text>{tracking?.sourcePage ?? submission.sourcePage}</Typography.Text>
            </LeadReadOnly>
          </Col>
          <Col xs={24} sm={12}>
            <LeadReadOnly label="Received at">
              <Typography.Text>{formatDateTime(submission.createdAt)}</Typography.Text>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {formatRelative(submission.createdAt)}
              </Typography.Text>
            </LeadReadOnly>
          </Col>
          <Col span={24}>
            <LeadReadOnly label="Page URL">
              <CapturedLink value={tracking?.pageUrl ?? submission.pageUrl} />
            </LeadReadOnly>
          </Col>
          <Col span={24}>
            <LeadReadOnly label="Referrer">
              <CapturedLink value={tracking?.referrer ?? submission.referrer} />
            </LeadReadOnly>
          </Col>

          {tracking?.visitorId ? (
            <Col xs={24} sm={12}>
              <LeadReadOnly label="Visitor">
                <Typography.Text code copyable={{ text: tracking.visitorId }}>
                  {tracking.visitorId}
                </Typography.Text>
              </LeadReadOnly>
            </Col>
          ) : null}
          {tracking?.sessionId ? (
            <Col xs={24} sm={12}>
              <LeadReadOnly label="Session">
                <Typography.Text code copyable={{ text: tracking.sessionId }}>
                  {tracking.sessionId}
                </Typography.Text>
              </LeadReadOnly>
            </Col>
          ) : null}
        </Row>

        {tracking && !hasTouch ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            No campaign evidence: the visitor came direct, or declined analytics. Either way the
            enquiry is complete.
          </Typography.Text>
        ) : null}

        {tracking?.firstTouch ? (
          <TouchBlock label="First touch" touch={tracking.firstTouch} />
        ) : null}
        {tracking?.lastTouch ? <TouchBlock label="Last touch" touch={tracking.lastTouch} /> : null}
      </Flex>
    </LeadSection>
  )
}
