import { EyeOutlined } from '@ant-design/icons'
import { Button, Flex, Typography } from 'antd'
import type { TableProps } from 'antd'
import { useState } from 'react'
import { DataTable } from '@/components/ui/DataTable'
import { EmptyState } from '@/components/ui/EmptyState'
import { SpamTag } from '@/features/leads/components/SpamTag'
import { SubmissionDrawer } from '@/features/leads/components/SubmissionDrawer'
import { SubmissionFilters } from '@/features/leads/components/SubmissionFilters'
import { useSubmissions } from '@/features/leads/hooks'
import { formatPhoneDisplay } from '@/features/leads/phone'
import { isSpamLead } from '@/features/leads/spam'
import type { FormKey, FormSubmission, LeadStage } from '@/features/leads/types'
import { leadPriorityLabel } from '@/features/leads/types'
import { useSourceLookup } from '@/features/sources/hooks'
import { StageTag } from '@/features/stages/components/StageTag'
import { PageContainer } from '@/layouts/AppLayout/PageContainer'
import { useDebouncedValue } from '@/lib/hooks/useDebouncedValue'
import { formatDate, formatDateTime } from '@/lib/utils/format'

type Columns<T> = NonNullable<TableProps<T>['columns']>

const PAGE_SIZE_DEFAULT = 10

const dash = (
  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
    —
  </Typography.Text>
)

/** Follow-up shown the way the From column pairs its two facts: date, then time. */
function FollowUpCell({ value }: { value: string | null }) {
  if (!value) {
    return dash
  }
  return (
    <Flex vertical gap={2}>
      <Typography.Text title={formatDateTime(value)}>
        {formatDate(value, 'DD MMM YYYY')}
      </Typography.Text>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {formatDate(value, 'HH:mm')}
      </Typography.Text>
    </Flex>
  )
}

export default function LeadsPage() {
  const [search, setSearch] = useState('')
  const [stage, setStage] = useState<LeadStage | 'all'>('all')
  const [formKey, setFormKey] = useState<FormKey | 'all'>('all')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(PAGE_SIZE_DEFAULT)
  const [openId, setOpenId] = useState<string | null>(null)

  const debouncedSearch = useDebouncedValue(search)

  const submissionsQuery = useSubmissions({
    page,
    pageSize,
    search: debouncedSearch || undefined,
    stage,
    formKey,
  })

  const rows = submissionsQuery.data?.items ?? []
  const { label: sourceLabel } = useSourceLookup()

  const handleReset = () => {
    setSearch('')
    setStage('all')
    setFormKey('all')
    setPage(1)
  }

  const columns: Columns<FormSubmission> = [
    {
      title: 'From',
      dataIndex: 'firstName',
      key: 'firstName',
      render: (_value, record) => (
        <Flex vertical gap={2} style={{ minWidth: 200 }}>
          <Flex gap={6} align="center">
            <Typography.Text strong>
              {record.firstName} {record.lastName}
            </Typography.Text>
            {isSpamLead(record) ? <SpamTag signals={record.spamSignals} /> : null}
          </Flex>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {record.email}
          </Typography.Text>
        </Flex>
      ),
    },
    {
      title: 'Phone',
      dataIndex: 'telephone',
      key: 'telephone',
      width: 170,
      render: (value: string | null, record) => {
        // A mobile the API could not normalise (a number quoted without its
        // trunk zero, a foreign format) still has the visitor's own text, so
        // the cell shows that instead of a dash that reads as "no phone".
        const display = formatPhoneDisplay(value ?? record.telephoneRaw)
        return display ? <Typography.Text>{display}</Typography.Text> : dash
      },
    },
    {
      title: 'Source',
      dataIndex: ['lead', 'source'],
      key: 'source',
      width: 170,
      render: (_value, record) =>
        record.lead.source ? (
          <Typography.Text>{sourceLabel(record.lead.source)}</Typography.Text>
        ) : (
          dash
        ),
    },
    {
      title: 'Stage',
      dataIndex: ['lead', 'stage'],
      key: 'stage',
      width: 130,
      render: (_value, record) => (record.lead.stage ? <StageTag slug={record.lead.stage} /> : '—'),
    },
    {
      title: 'Priority',
      dataIndex: ['lead', 'priority'],
      key: 'priority',
      width: 110,
      render: (_value, record) => (
        <Typography.Text>
          {record.lead.priority ? leadPriorityLabel(record.lead.priority) : '—'}
        </Typography.Text>
      ),
    },
    {
      title: 'Follow up',
      dataIndex: ['lead', 'followupDate'],
      key: 'followupDate',
      width: 150,
      render: (_value, record) => <FollowUpCell value={record.lead.followupDate} />,
    },
    {
      title: '',
      key: 'actions',
      width: 90,
      align: 'right',
      render: (_value, record) => (
        <Button type="text" icon={<EyeOutlined />} onClick={() => setOpenId(record.id)}>
          View
        </Button>
      ),
    },
  ]

  return (
    <PageContainer
      title="Leads"
      subtitle="Every website enquiry, with the stage, owner and priority your team has set."
    >
      <DataTable<FormSubmission>
        columns={columns}
        data={rows}
        loading={submissionsQuery.isFetching}
        total={submissionsQuery.data?.total}
        page={page}
        pageSize={pageSize}
        onPageChange={(nextPage, nextPageSize) => {
          setPage(nextPage)
          setPageSize(nextPageSize)
        }}
        rowKey="id"
        toolbar={
          <SubmissionFilters
            search={search}
            onSearchChange={(value) => {
              setSearch(value)
              setPage(1)
            }}
            stage={stage}
            onStageChange={(value) => {
              setStage(value)
              setPage(1)
            }}
            formKey={formKey}
            onFormKeyChange={(value) => {
              setFormKey(value)
              setPage(1)
            }}
            onReset={handleReset}
            resetDisabled={search.length === 0 && stage === 'all' && formKey === 'all'}
          />
        }
        empty={
          <EmptyState
            title={submissionsQuery.isError ? 'Could not load leads' : 'No leads yet'}
            description={
              submissionsQuery.isError
                ? 'The leads service did not answer. Check the API is running, then reload.'
                : 'Enquiries sent from the marketing site appear here. Spam is hidden unless you filter for it.'
            }
          />
        }
      />

      <SubmissionDrawer submissionId={openId} onClose={() => setOpenId(null)} />
    </PageContainer>
  )
}
