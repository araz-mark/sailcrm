import { EditOutlined, KeyOutlined, PlusOutlined, StopOutlined } from '@ant-design/icons'
import { App as AntApp, Button, Flex, Space, Typography } from 'antd'
import type { TableProps } from 'antd'
import { useState } from 'react'
import { ConfirmDelete } from '@/components/ui/ConfirmDelete'
import { DataTable } from '@/components/ui/DataTable'
import { EmptyState } from '@/components/ui/EmptyState'
import { StatusTag } from '@/components/ui/StatusTag'
import { RoleTag } from '@/features/users/components/RoleTag'
import { UserFilters } from '@/features/users/components/UserFilters'
import { UserFormDrawer } from '@/features/users/components/UserFormDrawer'
import type { UserFormValues } from '@/features/users/components/UserFormDrawer'
import { UserPasswordDrawer } from '@/features/users/components/UserPasswordDrawer'
import type { UserPasswordValues } from '@/features/users/components/UserPasswordDrawer'
import {
  useCreateUser,
  useDeactivateUser,
  useSetUserPassword,
  useUpdateUser,
  useUsers,
} from '@/features/users/hooks'
import type { User, UserListParams, UserRole, UserStatus } from '@/features/users/types'
import { getErrorMessage } from '@/lib/api/errors'
import { useDebouncedValue } from '@/lib/hooks/useDebouncedValue'
import { formatDate, formatRelative } from '@/lib/utils/format'

type Columns<T> = NonNullable<TableProps<T>['columns']>

const PAGE_SIZE_DEFAULT = 10

const createDefaults: Partial<UserFormValues> = {
  role: 'viewer',
}

function displayName(user: User): string {
  return user.name ?? user.email
}

/**
 * Staff roster rendered inside the Settings tabs. Self-contained: it owns its
 * filters, paging, and drawers so the Settings page stays presentational.
 */
export function UsersPanel() {
  const { message } = AntApp.useApp()

  const [search, setSearch] = useState('')
  const [role, setRole] = useState<UserRole | 'all'>('all')
  const [status, setStatus] = useState<UserStatus | 'all'>('all')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(PAGE_SIZE_DEFAULT)
  const [sort, setSort] = useState<{ field: string; order: 'asc' | 'desc' }>({
    field: 'createdAt',
    order: 'desc',
  })

  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<User | null>(null)
  const [passwordTarget, setPasswordTarget] = useState<User | null>(null)

  const debouncedSearch = useDebouncedValue(search)

  const params: UserListParams = {
    page,
    pageSize,
    search: debouncedSearch || undefined,
    role,
    status,
    sort: sort.field,
    order: sort.order,
  }

  const usersQuery = useUsers(params)
  const createMutation = useCreateUser()
  const updateMutation = useUpdateUser()
  const deactivateMutation = useDeactivateUser()
  const passwordMutation = useSetUserPassword()

  const openCreate = () => {
    setEditing(null)
    setFormOpen(true)
  }

  const openEdit = (user: User) => {
    setEditing(user)
    setFormOpen(true)
  }

  const closeForm = () => {
    setFormOpen(false)
    setEditing(null)
  }

  const handleSubmit = async (values: UserFormValues) => {
    try {
      if (editing) {
        await updateMutation.mutateAsync({
          id: editing.id,
          input: {
            email: values.email.trim(),
            name: values.name?.trim() || undefined,
            role: values.role,
            status: values.status ?? editing.status,
          },
        })
        message.success('User updated')
      } else {
        await createMutation.mutateAsync({
          email: values.email.trim(),
          name: values.name?.trim() || undefined,
          role: values.role,
          // The create form requires a password, so this is never empty in
          // practice; the backend stores only its hash.
          password: values.password ?? '',
        })
        message.success('User created')
      }
      closeForm()
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleSetPassword = async (values: UserPasswordValues) => {
    if (!passwordTarget) {
      return
    }

    try {
      await passwordMutation.mutateAsync({ id: passwordTarget.id, password: values.password })
      message.success('Password updated')
      setPasswordTarget(null)
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleDeactivate = async (user: User) => {
    try {
      await deactivateMutation.mutateAsync(user.id)
      message.success('Account deactivated')
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleReset = () => {
    setSearch('')
    setRole('all')
    setStatus('all')
    setPage(1)
  }

  const columns: Columns<User> = [
    {
      title: 'User',
      dataIndex: 'name',
      key: 'name',
      sorter: true,
      sortOrder: sort.field === 'name' ? (sort.order === 'asc' ? 'ascend' : 'descend') : null,
      render: (_value, record) => (
        <Flex vertical gap={2} style={{ minWidth: 240 }}>
          <Typography.Text strong>{displayName(record)}</Typography.Text>
          {record.name ? (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {record.email}
            </Typography.Text>
          ) : null}
        </Flex>
      ),
    },
    {
      title: 'Role',
      dataIndex: 'role',
      key: 'role',
      width: 120,
      render: (value: UserRole) => <RoleTag role={value} />,
    },
    {
      title: 'Status',
      dataIndex: 'status',
      key: 'status',
      width: 120,
      render: (value: string) => <StatusTag status={value} />,
    },
    {
      title: 'Last login',
      dataIndex: 'lastLoginAt',
      key: 'lastLoginAt',
      width: 160,
      sorter: true,
      sortOrder:
        sort.field === 'lastLoginAt' ? (sort.order === 'asc' ? 'ascend' : 'descend') : null,
      render: (value: string | undefined) => (
        <Typography.Text type={value ? undefined : 'secondary'}>
          {value ? formatRelative(value) : 'Never'}
        </Typography.Text>
      ),
    },
    {
      title: 'Created',
      dataIndex: 'createdAt',
      key: 'createdAt',
      width: 150,
      sorter: true,
      sortOrder: sort.field === 'createdAt' ? (sort.order === 'asc' ? 'ascend' : 'descend') : null,
      render: (value: string) => (
        <Typography.Text type="secondary">{formatDate(value)}</Typography.Text>
      ),
    },
    {
      title: '',
      key: 'actions',
      width: 260,
      align: 'right',
      render: (_value, record) => (
        <Space size={0}>
          <Button type="text" icon={<EditOutlined />} onClick={() => openEdit(record)}>
            Edit
          </Button>
          <Button type="text" icon={<KeyOutlined />} onClick={() => setPasswordTarget(record)}>
            Password
          </Button>
          <ConfirmDelete
            title={`Deactivate "${displayName(record)}"?`}
            description="They lose access immediately. The account is kept for audit history."
            disabled={record.status === 'inactive'}
            onConfirm={() => handleDeactivate(record)}
          >
            <Button
              type="text"
              danger
              icon={<StopOutlined />}
              disabled={record.status === 'inactive'}
            >
              Deactivate
            </Button>
          </ConfirmDelete>
        </Space>
      ),
    },
  ]

  return (
    <Flex vertical gap={16}>
      <Typography.Text type="secondary">
        Accounts are created here by an administrator; there is no public signup. Deactivating an
        account keeps it for audit history.
      </Typography.Text>

      <DataTable<User>
        columns={columns}
        data={usersQuery.data?.items}
        loading={usersQuery.isFetching}
        total={usersQuery.data?.total}
        page={page}
        pageSize={pageSize}
        onPageChange={(nextPage, nextPageSize) => {
          setPage(nextPage)
          setPageSize(nextPageSize)
        }}
        onSortChange={(field, order) => {
          setSort({ field, order })
          setPage(1)
        }}
        rowKey="id"
        toolbar={
          <UserFilters
            search={search}
            onSearchChange={(value) => {
              setSearch(value)
              setPage(1)
            }}
            role={role}
            onRoleChange={(value) => {
              setRole(value)
              setPage(1)
            }}
            status={status}
            onStatusChange={(value) => {
              setStatus(value)
              setPage(1)
            }}
            onReset={handleReset}
            resetDisabled={search.length === 0 && role === 'all' && status === 'all'}
            extra={
              <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
                New user
              </Button>
            }
          />
        }
        empty={
          <EmptyState
            title="No staff match"
            description="Adjust the filters, or create the first account."
            action={
              <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
                New user
              </Button>
            }
          />
        }
      />

      <UserFormDrawer
        open={formOpen}
        mode={editing ? 'edit' : 'create'}
        initialValues={
          editing
            ? {
                name: editing.name,
                email: editing.email,
                role: editing.role,
                status: editing.status,
              }
            : createDefaults
        }
        submitting={createMutation.isPending || updateMutation.isPending}
        onClose={closeForm}
        onSubmit={handleSubmit}
      />

      <UserPasswordDrawer
        open={passwordTarget !== null}
        userName={passwordTarget ? displayName(passwordTarget) : undefined}
        submitting={passwordMutation.isPending}
        onClose={() => setPasswordTarget(null)}
        onSubmit={handleSetPassword}
      />
    </Flex>
  )
}
