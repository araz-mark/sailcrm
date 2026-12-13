import { Col, Form, Input, Row, Select } from 'antd'
import { FormDrawer } from '@/components/ui/FormDrawer'
import { passwordHint, passwordRules } from '@/features/users/passwordPolicy'
import type { UserRole, UserStatus } from '@/features/users/types'

const roleOptions: { value: UserRole; label: string }[] = [
  { value: 'admin', label: 'Admin — full access' },
  { value: 'editor', label: 'Editor — content and pricing' },
  { value: 'viewer', label: 'Viewer — read-only' },
]

const statusOptions: { value: UserStatus; label: string }[] = [
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
]

/** Form shape shared by the create and edit drawers. */
export interface UserFormValues {
  name?: string
  email: string
  role: UserRole
  status?: UserStatus
  password?: string
}

interface UserFormDrawerProps {
  open: boolean
  mode: 'create' | 'edit'
  initialValues?: Partial<UserFormValues>
  submitting?: boolean
  onClose: () => void
  onSubmit: (values: UserFormValues) => Promise<void> | void
}

export function UserFormDrawer({
  open,
  mode,
  initialValues,
  submitting = false,
  onClose,
  onSubmit,
}: UserFormDrawerProps) {
  const isCreate = mode === 'create'

  return (
    <FormDrawer<UserFormValues>
      open={open}
      title={isCreate ? 'New user' : 'Edit user'}
      initialValues={initialValues}
      submitting={submitting}
      onClose={onClose}
      onSubmit={onSubmit}
      submitText={isCreate ? 'Create user' : 'Save changes'}
    >
      <Row gutter={12}>
        <Col xs={24} md={12}>
          <Form.Item
            name="name"
            label="Full name"
            rules={[{ max: 150, message: 'Keep the name under 150 characters' }]}
          >
            <Input placeholder="e.g. Sana Malik" autoFocus />
          </Form.Item>
        </Col>
        <Col xs={24} md={12}>
          <Form.Item
            name="email"
            label="Email"
            rules={[
              { required: true, message: 'Enter the login email' },
              { type: 'email', message: 'Enter a valid email address' },
            ]}
          >
            <Input placeholder="name@sialaccountants.com" autoComplete="off" />
          </Form.Item>
        </Col>
      </Row>

      <Row gutter={12}>
        <Col xs={24} md={isCreate ? 24 : 12}>
          <Form.Item name="role" label="Role" rules={[{ required: true, message: 'Pick a role' }]}>
            <Select options={roleOptions} placeholder="What may this account do?" />
          </Form.Item>
        </Col>
        {isCreate ? null : (
          <Col xs={24} md={12}>
            <Form.Item
              name="status"
              label="Status"
              rules={[{ required: true, message: 'Pick a status' }]}
            >
              <Select options={statusOptions} />
            </Form.Item>
          </Col>
        )}
      </Row>

      {isCreate ? (
        <Form.Item
          name="password"
          label="Initial password"
          extra={`${passwordHint} Share it with the user directly — there is no invitation email.`}
          rules={passwordRules}
        >
          <Input.Password placeholder="At least 8 characters" autoComplete="new-password" />
        </Form.Item>
      ) : null}
    </FormDrawer>
  )
}
