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
import { StageFormDrawer } from '@/features/stages/components/StageFormDrawer'
import type { StageFormValues } from '@/features/stages/components/StageFormDrawer'
import {
  useCreateLeadStage,
  useDeleteLeadStage,
  useLeadStages,
  useReorderLeadStages,
  useUpdateLeadStage,
} from '@/features/stages/hooks'
import type { LeadStage } from '@/features/stages/types'
import { isBuiltInStage } from '@/features/stages/types'
import { getErrorMessage } from '@/lib/api/errors'
import { formatDate } from '@/lib/utils/format'

type Columns<T> = NonNullable<TableProps<T>['columns']>

/**
 * The lead pipeline, rendered inside Settings.
 *
 * Stages are the steps a lead moves through ("New", "Email sent", "Meeting
 * booked"). The list is short and never paginated, so the arrows reorder it
 * directly; every write is refused by the backend for non-admins, matching the
 * Users tab beside it.
 */
export function StagesPanel() {
  const { message } = AntApp.useApp()

  const stagesQuery = useLeadStages()
  const createMutation = useCreateLeadStage()
  const updateMutation = useUpdateLeadStage()
  const deleteMutation = useDeleteLeadStage()
  const reorderMutation = useReorderLeadStages()

  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<LeadStage | null>(null)

  const stages = stagesQuery.data ?? []

  const openCreate = () => {
    setEditing(null)
    setFormOpen(true)
  }

  const openEdit = (stage: LeadStage) => {
    setEditing(stage)
    setFormOpen(true)
  }

  const closeForm = () => {
    setFormOpen(false)
    setEditing(null)
  }

  const handleSubmit = async (values: StageFormValues) => {
    try {
      if (editing) {
        await updateMutation.mutateAsync({ id: editing.id, input: { name: values.name.trim() } })
        message.success('Stage renamed')
      } else {
        await createMutation.mutateAsync({ name: values.name.trim() })
        message.success('Stage added')
      }
      closeForm()
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleToggleActive = async (stage: LeadStage) => {
    try {
      await updateMutation.mutateAsync({ id: stage.id, input: { isActive: !stage.isActive } })
      message.success(stage.isActive ? 'Stage deactivated' : 'Stage activated')
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleDelete = async (stage: LeadStage) => {
    try {
      await deleteMutation.mutateAsync(stage.id)
      message.success('Stage deleted')
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  /**
   * One step up or down re-sends the whole pipeline: a single position update
   * cannot express "move before my predecessor" without a temporary collision.
   */
  const handleMove = async (index: number, direction: -1 | 1) => {
    const target = index + direction
    if (target < 0 || target >= stages.length) {
      return
    }

    const ordered = [...stages]
    const [moved] = ordered.splice(index, 1)
    if (!moved) {
      return
    }
    ordered.splice(target, 0, moved)

    try {
      await reorderMutation.mutateAsync(ordered.map((stage) => stage.id))
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const columns: Columns<LeadStage> = [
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
              disabled={index === stages.length - 1 || reorderMutation.isPending}
              onClick={() => handleMove(index, 1)}
              aria-label={`Move ${record.name} down`}
            />
          </Tooltip>
        </Flex>
      ),
    },
    {
      title: 'Stage',
      dataIndex: 'name',
      key: 'name',
      render: (_value, record) => (
        <Flex vertical gap={2} style={{ minWidth: 220 }}>
          <Flex gap={8} align="center">
            <Typography.Text strong>{record.name}</Typography.Text>
            {isBuiltInStage(record.slug) ? (
              <Tooltip title="The website files leads here automatically">
                <Tag color="default">Built-in</Tag>
              </Tooltip>
            ) : null}
          </Flex>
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
      render: (_value, record) => {
        // "new" and "spam" are where the website files leads by itself.
        const intakeStage = record.slug === 'new' || record.slug === 'spam'

        return (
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
              description={
                intakeStage
                  ? 'The website files leads here. Once it is gone they fall back to the first active stage. Leads still in this stage block the delete.'
                  : 'Leads still filed under this stage block the delete — move them first.'
              }
              onConfirm={() => handleDelete(record)}
            >
              <Button type="text" danger>
                Delete
              </Button>
            </ConfirmDelete>
          </Space>
        )
      },
    },
  ]

  return (
    <Flex vertical gap={16}>
      <DataTable<LeadStage>
        columns={columns}
        data={stagesQuery.data}
        loading={stagesQuery.isFetching}
        rowKey="id"
        toolbar={
          <Flex vertical gap={12}>
            <Alert
              type="info"
              showIcon
              message="Leads move through these stages in order"
              description="Hiding a stage only takes it out of the pickers — leads already in it keep it. Delete needs every lead moved first, and the website always files new enquiries under a stage that is left."
            />
            <Flex justify="space-between" align="center" wrap gap={12}>
              <Typography.Text type="secondary">
                {stages.length} {stages.length === 1 ? 'stage' : 'stages'} in this pipeline
              </Typography.Text>
              <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
                New stage
              </Button>
            </Flex>
          </Flex>
        }
        empty={
          <EmptyState
            title="No stages yet"
            description="Every lead needs a stage, so add the first one to start the pipeline."
            action={
              <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
                New stage
              </Button>
            }
          />
        }
      />

      <StageFormDrawer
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
