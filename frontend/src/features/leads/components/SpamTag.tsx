import { BugOutlined } from '@ant-design/icons'
import { Flex, Tag, Tooltip } from 'antd'
import { spamSignalLabel } from '@/features/leads/spam'

interface SpamTagProps {
  /** Why intake flagged the lead; empty when staff moved it into spam by hand. */
  signals: string[]
}

/**
 * The spam badge, identical in the leads table and the lead drawer.
 *
 * It is deliberately louder than a stage tag: a spam lead sits in the same list
 * as genuine enquiries, so the row has to be recognisable at a glance. The
 * tooltip carries the reason, because "spam" alone is not something staff can
 * check or override.
 */
export function SpamTag({ signals }: SpamTagProps) {
  const reasons = signals.length
    ? signals.map(spamSignalLabel)
    : ['Moved to the spam stage by staff']

  return (
    <Tooltip
      title={
        <Flex vertical gap={2}>
          {reasons.map((reason) => (
            <span key={reason}>{reason}</span>
          ))}
        </Flex>
      }
    >
      <Tag color="red" icon={<BugOutlined />} style={{ marginInlineEnd: 0, fontWeight: 600 }}>
        Spam
      </Tag>
    </Tooltip>
  )
}
