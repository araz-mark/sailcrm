import { Form, Input } from 'antd'
import { FormDrawer } from '@/components/ui/FormDrawer'

/** Form shape shared by the add and rename drawers. */
export interface SourceFormValues {
  name: string
}

interface SourceFormDrawerProps {
  open: boolean
  mode: 'create' | 'edit'
  initialValues?: Partial<SourceFormValues>
  submitting?: boolean
  onClose: () => void
  onSubmit: (values: SourceFormValues) => Promise<void> | void
}

export function SourceFormDrawer({
  open,
  mode,
  initialValues,
  submitting = false,
  onClose,
  onSubmit,
}: SourceFormDrawerProps) {
  const isCreate = mode === 'create'

  return (
    <FormDrawer<SourceFormValues>
      open={open}
      title={isCreate ? 'New source' : 'Rename source'}
      initialValues={initialValues}
      submitting={submitting}
      onClose={onClose}
      onSubmit={onSubmit}
      submitText={isCreate ? 'Add source' : 'Save changes'}
    >
      <Form.Item
        name="name"
        label="Source name"
        extra={
          isCreate
            ? 'Added to the end of the list — use the arrows to place it. Leads store an internal slug derived from this name, so it never changes.'
            : 'Leads keep the slug they were filed under; only the label staff see changes.'
        }
        rules={[
          { required: true, message: 'Enter the source name' },
          { max: 80, message: 'Keep the name under 80 characters' },
        ]}
      >
        <Input placeholder="e.g. Google Ads" autoFocus />
      </Form.Item>
    </FormDrawer>
  )
}
