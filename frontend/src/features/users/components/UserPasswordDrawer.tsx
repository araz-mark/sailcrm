import { Form, Input } from 'antd'
import { FormDrawer } from '@/components/ui/FormDrawer'
import { passwordHint, passwordRules } from '@/features/users/passwordPolicy'

export interface UserPasswordValues {
  password: string
}

interface UserPasswordDrawerProps {
  open: boolean
  userName?: string
  submitting?: boolean
  onClose: () => void
  onSubmit: (values: UserPasswordValues) => Promise<void> | void
}

/**
 * Administrator password override. The backend has no invitation or reset
 * email, so this is the recovery path for a locked-out account.
 */
export function UserPasswordDrawer({
  open,
  userName,
  submitting = false,
  onClose,
  onSubmit,
}: UserPasswordDrawerProps) {
  return (
    <FormDrawer<UserPasswordValues>
      open={open}
      title={userName ? `Reset password — ${userName}` : 'Reset password'}
      submitting={submitting}
      onClose={onClose}
      onSubmit={onSubmit}
      submitText="Set password"
    >
      <Form.Item
        name="password"
        label="New password"
        extra={`${passwordHint} The user's current sessions stay valid until they sign out.`}
        rules={passwordRules}
      >
        <Input.Password placeholder="At least 8 characters" autoComplete="new-password" autoFocus />
      </Form.Item>
    </FormDrawer>
  )
}
