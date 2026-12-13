import { DownOutlined } from '@ant-design/icons'
import { Button, Divider, Flex, Typography, theme } from 'antd'
import { useId, useState } from 'react'
import type { ReactNode } from 'react'

interface LeadSectionProps {
  title: string
  description?: string
  extra?: ReactNode
  /** Turn the heading into a disclosure so the block can stay out of the way. */
  collapsible?: boolean
  /** Start expanded; only meaningful with `collapsible`. */
  defaultOpen?: boolean
  children: ReactNode
}

/** One titled block of the lead view, separated by a hairline rule. */
export function LeadSection({
  title,
  description,
  extra,
  collapsible = false,
  defaultOpen = false,
  children,
}: LeadSectionProps) {
  const { token } = theme.useToken()
  const [open, setOpen] = useState(() => !collapsible || defaultOpen)
  const contentId = useId()

  const header = (
    <Flex
      align="flex-start"
      justify="space-between"
      gap={12}
      style={{ marginBottom: collapsible ? 2 : 10, width: '100%' }}
    >
      <div style={{ flex: 1, minWidth: 0 }}>
        <Typography.Text strong style={{ fontSize: 13 }}>
          {title}
        </Typography.Text>
        {description ? (
          <Typography.Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
            {description}
          </Typography.Text>
        ) : null}
      </div>
      {extra}
      {collapsible ? (
        <DownOutlined
          aria-hidden
          style={{
            fontSize: 12,
            color: token.colorTextSecondary,
            marginTop: 4,
            transform: open ? 'rotate(180deg)' : 'none',
            transition: 'transform 0.2s',
          }}
        />
      ) : null}
    </Flex>
  )

  return (
    <section aria-label={title}>
      {collapsible ? (
        <Button
          type="text"
          block
          onClick={() => setOpen((current) => !current)}
          aria-expanded={open}
          aria-controls={contentId}
          // Padding gives the heading room inside its own hover surface; the
          // negative margins keep the title flush with the sections above while
          // that surface bleeds into the gutter instead of the text shifting.
          style={{
            height: 'auto',
            // `block` fixes the width at 100%; adding back both gutters lets the
            // surface grow into them instead of sliding to the left.
            width: 'calc(100% + 16px)',
            padding: 8,
            margin: '-8px -8px 0',
            textAlign: 'left',
          }}
        >
          {header}
        </Button>
      ) : (
        header
      )}
      <Divider style={{ margin: 0, borderColor: token.colorBorderSecondary }} />
      {/* Kept mounted while collapsed so `aria-controls` always resolves. */}
      <div id={contentId} hidden={!open} style={{ paddingTop: 14 }}>
        {children}
      </div>
    </section>
  )
}
