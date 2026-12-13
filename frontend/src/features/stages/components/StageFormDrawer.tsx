import { Form, Input } from 'antd'
import { FormDrawer } from '@/components/ui/FormDrawer'

/** Form shape shared by the add and rename drawers. */
export interface StageFormValues {
  name: string
}

interface StageFormDrawerProps {
  open: boolean
  mode: 'create' | 'edit'
  initialValues?: Partial<StageFormValues>
  submitting?: boolean
  onClose: () => void
  onSubmit: (values: StageFormValues) => Promise<void> | void
}

export function StageFormDrawer({
  open,
  mode,
  initialValues,
  submitting = false,
  onClose,
  onSubmit,
}: StageFormDrawerProps) {
  const isCreate = mode === 'create'

  return (
    <FormDrawer<StageFormValues>
      open={open}
      title={isCreate ? 'New stage' : 'Rename stage'}
      initialValues={initialValues}
      submitting={submitting}
      onClose={onClose}
      onSubmit={onSubmit}
      submitText={isCreate ? 'Add stage' : 'Save changes'}
    >
      <Form.Item
        name="name"
        label="Stage name"
        extra={
          isCreate
            ? 'Added to the end of the pipeline — use the arrows to place it. Leads store an internal slug derived from this name, so it never changes.'
            : 'Leads keep the slug they were filed under; only the label staff see changes.'
        }
        rules={[
          { required: true, message: 'Enter the stage name' },
          { max: 80, message: 'Keep the name under 80 characters' },
        ]}
      >
        <Input placeholder="e.g. Email sent" autoFocus />
      </Form.Item>
    </FormDrawer>
  )
}
