import {
  CalendarOutlined,
  ProfileOutlined,
  ReloadOutlined,
  VideoCameraOutlined,
  WarningOutlined,
} from '@ant-design/icons'
import { Button, Card, Col, Flex, Row, Select, Switch, Tooltip, Typography } from 'antd'
import { useState } from 'react'
import { EmptyState } from '@/components/ui/EmptyState'
import { StatCard } from '@/components/ui/StatCard'
import { FollowupQueueTable } from '@/features/dashboard/components/FollowupQueueTable'
import { SubmissionDrawer } from '@/features/leads/components/SubmissionDrawer'
import { useFollowupQueue } from '@/features/leads/hooks'
import type { FollowupLead } from '@/features/leads/types'
import { PageContainer } from '@/layouts/AppLayout/PageContainer'
import { formatNumber, formatRelative } from '@/lib/utils/format'

/**
 * The windows the backend accepts (it clamps at 90). Seven and fourteen days
 * are the working weeks; thirty is the default the queue was designed around.
 */
const windowOptions = [7, 14, 30, 60, 90].map((days) => ({
  value: days,
  label: `Next ${days} days`,
}))

/**
 * The admin dashboard's first paint: who needs chasing.
 *
 * One cached read (`GET /api/v1/dashboard/followups`) returns every lead whose
 * follow-up date falls inside the window plus every overdue lead that is still
 * open, each shaped as its own drawer. That is why the table can be rendered
 * from a single payload and a row opens without another request.
 */
export default function DashboardPage() {
  const [days, setDays] = useState(30)
  const [includeSpam, setIncludeSpam] = useState(false)
  // Bumping this asks the backend to rebuild instead of serving its cached
  // copy; it is part of the query key, so the rebuild lands in its own entry.
  const [refreshToken, setRefreshToken] = useState(0)
  // The open row is held whole: the drawer renders it as-is, and a filter
  // change underneath must not empty the drawer a reader is working in.
  const [openLead, setOpenLead] = useState<FollowupLead | null>(null)

  const queueQuery = useFollowupQueue({ days, includeSpam, refreshToken })
  const items = queueQuery.data?.items
  const meta = queueQuery.data?.meta

  const withMeeting = items?.filter((lead) => lead.booking !== null).length ?? 0

  const freshness = meta
    ? `${meta.cached ? 'Served from cache' : 'Freshly built'} · ${formatRelative(meta.generatedAt)}`
    : null

  return (
    <PageContainer
      title="Dashboard"
      subtitle="Every lead due a follow-up: the dates coming up in the window, plus anything overdue that is still open."
      actions={
        <Flex align="center" gap={8}>
          {queueQuery.isFetching && !queueQuery.isPending ? (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              Refreshing…
            </Typography.Text>
          ) : null}
          <Tooltip title="Rebuild the queue instead of reading the cached copy">
            <Button
              icon={<ReloadOutlined />}
              loading={refreshToken > 0 && queueQuery.isFetching}
              onClick={() => setRefreshToken((token) => token + 1)}
            >
              Refresh
            </Button>
          </Tooltip>
        </Flex>
      }
    >
      <Flex vertical gap={24}>
        <Row gutter={[16, 16]}>
          <Col xs={24} sm={12} xl={6}>
            <StatCard
              label="Overdue"
              value={formatNumber(meta?.overdueItems)}
              icon={<WarningOutlined />}
              hint="Past their date and still open"
              loading={queueQuery.isPending}
            />
          </Col>
          <Col xs={24} sm={12} xl={6}>
            <StatCard
              label={`Next ${meta?.windowDays ?? days} days`}
              value={formatNumber(meta?.upcomingItems)}
              icon={<CalendarOutlined />}
              hint="Follow-ups coming up, whatever the stage"
              loading={queueQuery.isPending}
            />
          </Col>
          <Col xs={24} sm={12} xl={6}>
            <StatCard
              label="In the queue"
              value={formatNumber(meta?.totalItems)}
              icon={<ProfileOutlined />}
              hint={meta ? `Capped at ${meta.limit} rows per load` : undefined}
              loading={queueQuery.isPending}
            />
          </Col>
          <Col xs={24} sm={12} xl={6}>
            <StatCard
              label="With a meeting"
              value={formatNumber(withMeeting)}
              icon={<VideoCameraOutlined />}
              hint="Discovery calls already booked"
              loading={queueQuery.isPending}
            />
          </Col>
        </Row>

        <Card
          title="Follow-up queue"
          extra={
            freshness ? (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {freshness}
              </Typography.Text>
            ) : null
          }
        >
          <FollowupQueueTable
            items={items}
            loading={queueQuery.isFetching}
            onOpen={setOpenLead}
            toolbar={
              <Flex wrap align="center" gap={16}>
                <Select<number>
                  value={days}
                  options={windowOptions}
                  onChange={setDays}
                  style={{ width: 160 }}
                  aria-label="Follow-up window"
                />
                <Flex align="center" gap={8}>
                  <Switch
                    checked={includeSpam}
                    onChange={setIncludeSpam}
                    aria-label="Include spam leads"
                  />
                  <Typography.Text>Include spam</Typography.Text>
                </Flex>
              </Flex>
            }
            empty={
              <EmptyState
                title={queueQuery.isError ? 'Could not load the queue' : 'Nothing due'}
                description={
                  queueQuery.isError
                    ? 'The dashboard service did not answer. Check the API is running, then refresh.'
                    : `No follow-ups inside the next ${days} days, and no overdue lead is still open. Widen the window to look further ahead.`
                }
              />
            }
          />
        </Card>
      </Flex>

      <SubmissionDrawer
        submissionId={openLead?.id ?? null}
        prefetched={openLead}
        onSaved={(saved) =>
          // Keep the row's queue facts (booking, tracking, bucket) and take the
          // server's copy of everything the editor just wrote.
          setOpenLead((current) =>
            current && current.id === saved.id ? { ...current, ...saved } : current,
          )
        }
        onClose={() => setOpenLead(null)}
      />
    </PageContainer>
  )
}
