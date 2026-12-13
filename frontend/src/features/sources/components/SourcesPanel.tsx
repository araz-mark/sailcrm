import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  EditOutlined,
  PlusOutlined,
  StopOutlined,
  UndoOutlined,
} from '@ant-design/icons'
import { Alert, App as AntApp, Button, Flex, Space, Tag, Tooltip, Typography } from 'antd'
import type { TableProps } from 'antd'
import { useState } from 'react'
import { ConfirmDelete } from '@/components/ui/ConfirmDelete'
import { DataTable } from '@/components/ui/DataTable'
import { EmptyState } from '@/components/ui/EmptyState'
import { SourceFormDrawer } from '@/features/sources/components/SourceFormDrawer'
import type { SourceFormValues } from '@/features/sources/components/SourceFormDrawer'
import {
  useCreateLeadSource,
  useDeleteLeadSource,
  useLeadSources,
  useReorderLeadSources,
  useUpdateLeadSource,
} from '@/features/sources/hooks'
import type { LeadSource } from '@/features/sources/types'
import { getErrorMessage } from '@/lib/api/errors'
import { formatDate } from '@/lib/utils/format'

type Columns<T> = NonNullable<TableProps<T>['columns']>

/**
 * The marketing source catalogue, rendered inside Settings.
 *
 * Sources are the channels a lead can be attributed to ("Google Ads", "Facebook
 * ads", "SEO website"). Nothing is pre-filled — an empty list is the expected
 * first visit — and every write is refused by the backend for non-admins,
 * matching the Stages tab beside it.
 */
export function SourcesPanel() {
  const { message } = AntApp.useApp()

  const sourcesQuery = useLeadSources()
  const createMutation = useCreateLeadSource()
  const updateMutation = useUpdateLeadSource()
  const deleteMutation = useDeleteLeadSource()
  const reorderMutation = useReorderLeadSources()

  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<LeadSource | null>(null)

  const sources = sourcesQuery.data ?? []

  const openCreate = () => {
    setEditing(null)
    setFormOpen(true)
  }

  const openEdit = (source: LeadSource) => {
    setEditing(source)
    setFormOpen(true)
  }

  const closeForm = () => {
    setFormOpen(false)
    setEditing(null)
  }

  const handleSubmit = async (values: SourceFormValues) => {
    try {
      if (editing) {
        await updateMutation.mutateAsync({ id: editing.id, input: { name: values.name.trim() } })
        message.success('Source renamed')
      } else {
        await createMutation.mutateAsync({ name: values.name.trim() })
        message.success('Source added')
      }
      closeForm()
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleToggleActive = async (source: LeadSource) => {
    try {
      await updateMutation.mutateAsync({ id: source.id, input: { isActive: !source.isActive } })
      message.success(source.isActive ? 'Source deactivated' : 'Source activated')
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleDelete = async (source: LeadSource) => {
    try {
      await deleteMutation.mutateAsync(source.id)
      message.success('Source deleted')
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  /**
   * One step up or down re-sends the whole catalogue: a single position update
   * cannot express "move before my predecessor" without a temporary collision.
   */
  const handleMove = async (index: number, direction: -1 | 1) => {
    const target = index + direction
    if (target < 0 || target >= sources.length) {
      return
    }

    const ordered = [...sources]
    const [moved] = ordered.splice(index, 1)
    if (!moved) {
      return
    }
    ordered.splice(target, 0, moved)

    try {
      await reorderMutation.mutateAsync(ordered.map((source) => source.id))
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const columns: Columns<LeadSource> = [
    {
      title: 'Order',
      key: 'order',
      width: 130,
      render: (_value, record, index) => (
        <Flex align="center" gap={2}>
          <Typography.Text type="secondary" style={{ minWidth: 18, fontSize: 12 }}>
            {index + 1}
          </Typography.Text>
          <Tooltip title="Move up">
            <Button
              size="small"
              type="text"
              icon={<ArrowUpOutlined />}
              disabled={index === 0 || reorderMutation.isPending}
              onClick={() => handleMove(index, -1)}
              aria-label={`Move ${record.name} up`}
            />
          </Tooltip>
          <Tooltip title="Move down">
            <Button
              size="small"
              type="text"
              icon={<ArrowDownOutlined />}
              disabled={index === sources.length - 1 || reorderMutation.isPending}
              onClick={() => handleMove(index, 1)}
              aria-label={`Move ${record.name} down`}
            />
          </Tooltip>
        </Flex>
      ),
    },
    {
      title: 'Source',
      dataIndex: 'name',
      key: 'name',
      render: (_value, record) => (
        <Flex vertical gap={2} style={{ minWidth: 220 }}>
          <Typography.Text strong>{record.name}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {record.slug}
          </Typography.Text>
        </Flex>
      ),
    },
    {
      title: 'Status',
      dataIndex: 'isActive',
      key: 'isActive',
      width: 110,
      render: (value: boolean) =>
        value ? <Tag color="success">Active</Tag> : <Tag color="default">Inactive</Tag>,
    },
    {
      title: 'Updated',
      dataIndex: 'updatedAt',
      key: 'updatedAt',
      width: 150,
      render: (value: string) => (
        <Typography.Text type="secondary">{value ? formatDate(value) : '—'}</Typography.Text>
      ),
    },
    {
      title: '',
      key: 'actions',
      width: 300,
      align: 'right',
      render: (_value, record) => (
        <Space size={0}>
          <Button type="text" icon={<EditOutlined />} onClick={() => openEdit(record)}>
            Rename
          </Button>
          <Button
            type="text"
            icon={record.isActive ? <StopOutlined /> : <UndoOutlined />}
            onClick={() => handleToggleActive(record)}
          >
            {record.isActive ? 'Hide' : 'Show'}
          </Button>
          <ConfirmDelete
            title={`Delete "${record.name}"?`}
            description="Leads attributed to this source block the delete — change them first."
            onConfirm={() => handleDelete(record)}
          >
            <Button type="text" danger>
              Delete
            </Button>
          </ConfirmDelete>
        </Space>
      ),
    },
  ]

  return (
    <Flex vertical gap={16}>
      <DataTable<LeadSource>
        columns={columns}
        data={sourcesQuery.data}
        loading={sourcesQuery.isFetching}
        rowKey="id"
        toolbar={
          <Flex vertical gap={12}>
            <Alert
              type="info"
              showIcon
              message="Track where your enquiries come from"
              description="Add the channels you actually use — Google Ads, Facebook ads, SEO, referrals. Staff pick one on each lead, and hiding a source only takes it out of the pickers; leads already attributed to it keep it."
            />
            <Flex justify="space-between" align="center" wrap gap={12}>
              <Typography.Text type="secondary">
                {sources.length} {sources.length === 1 ? 'source' : 'sources'} in this list
              </Typography.Text>
              <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
                New source
              </Button>
            </Flex>
          </Flex>
        }
        empty={
          <EmptyState
            title="No sources yet"
            description="Add the channels your enquiries come from, then staff can attribute each lead to one."
            action={
              <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
                New source
              </Button>
            }
          />
        }
      />

      <SourceFormDrawer
        open={formOpen}
        mode={editing ? 'edit' : 'create'}
        initialValues={editing ? { name: editing.name } : undefined}
        submitting={createMutation.isPending || updateMutation.isPending}
        onClose={closeForm}
        onSubmit={handleSubmit}
      />
    </Flex>
  )
}
