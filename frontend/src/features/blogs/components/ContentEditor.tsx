import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  BoldOutlined,
  ClearOutlined,
  DeleteOutlined,
  DisconnectOutlined,
  LinkOutlined,
  UnderlineOutlined,
} from '@ant-design/icons'
import {
  App as AntApp,
  Button,
  Flex,
  Input,
  Popover,
  Segmented,
  Switch,
  Tooltip,
  Typography,
  theme,
} from 'antd'
import type { MouseEvent } from 'react'
import { useRef, useState } from 'react'
import { InlineEditor } from '@/features/blogs/components/InlineEditor'
import type { InlineEditorHandle } from '@/features/blogs/components/InlineEditor'
import { TableBlockEditor } from '@/features/blogs/components/TableBlockEditor'
import { blockPalette, textColorOptions } from '@/features/blogs/catalog'
import type { BlockPaletteEntry } from '@/features/blogs/catalog'
import {
  countWords,
  createBlock,
  headingAnchor,
  isInlineBlock,
  readingTimeFor,
} from '@/features/blogs/lib/blocks'
import type {
  BlogBlock,
  BlogHeadingBlock,
  BlogHeadingLevel,
  BlogNoteBlock,
  BlogParagraphBlock,
  BlogQuoteBlock,
  BlogTableBlock,
} from '@/features/blogs/types'
import { radii } from '@/theme/tokens'

interface ContentEditorProps {
  blocks: BlogBlock[]
  onChange: (blocks: BlogBlock[]) => void
}

const blockLabels: Record<BlogBlock['type'], string> = {
  heading: 'Heading',
  paragraph: 'Paragraph',
  quote: 'Quote',
  table: 'Table',
  note: 'Note',
}

function blockLabel(block: BlogBlock): string {
  return block.type === 'heading' ? `H${block.level}` : blockLabels[block.type]
}

/**
 * The article body editor: an ordered list of blocks, each one serialized by
 * `serializeBlocks()` into the marketing site's article markup.
 *
 * Formatting (bold, underline, colour, links) applies to the block that last
 * had focus. Headings, tables and note labels are plain inputs; paragraphs,
 * quotes and note text use `InlineEditor`.
 */
export function ContentEditor({ blocks, onChange }: ContentEditorProps) {
  const { token } = theme.useToken()
  const { message } = AntApp.useApp()

  const [activeBlockId, setActiveBlockId] = useState<string | null>(null)
  const [linkOpen, setLinkOpen] = useState(false)
  const [linkUrl, setLinkUrl] = useState('')
  const editors = useRef<Record<string, InlineEditorHandle | null>>({})

  const activeBlock = blocks.find((block) => block.id === activeBlockId)
  const activeInline = activeBlock && isInlineBlock(activeBlock) ? activeBlock : null
  const toolbarDisabled = activeInline === null

  const updateBlock = (next: BlogBlock) => {
    onChange(blocks.map((block) => (block.id === next.id ? next : block)))
  }

  const removeBlock = (id: string) => {
    onChange(blocks.filter((block) => block.id !== id))
    if (activeBlockId === id) {
      setActiveBlockId(null)
    }
  }

  const moveBlock = (index: number, direction: -1 | 1) => {
    const target = index + direction
    if (target < 0 || target >= blocks.length) {
      return
    }
    const next = [...blocks]
    const moved = next[index]
    if (!moved) {
      return
    }
    next.splice(index, 1)
    next.splice(target, 0, moved)
    onChange(next)
  }

  const addBlock = (entry: BlockPaletteEntry) => {
    const block = createBlock(entry.type, entry.level)
    onChange([...blocks, block])
    setActiveBlockId(block.id)
  }

  const applyCommand = (command: string, value?: string) => {
    if (!activeBlockId) {
      return
    }
    editors.current[activeBlockId]?.applyCommand(command, value)
  }

  /** Keeps the contenteditable selection when a toolbar button is pressed. */
  const keepSelection = (event: MouseEvent<HTMLElement>) => {
    event.preventDefault()
  }

  const insertLink = () => {
    const url = linkUrl.trim()
    if (!url) {
      return
    }
    if (!/^(https?:\/\/|mailto:|tel:|\/|#)/i.test(url)) {
      message.error('Use a full URL (https://…) or an internal path starting with “/”')
      return
    }
    applyCommand('createLink', url)
    setLinkUrl('')
    setLinkOpen(false)
  }

  const linkPopover = (
    <Flex vertical gap={8} style={{ width: 268 }}>
      <Input
        size="small"
        autoFocus
        value={linkUrl}
        onChange={(event) => setLinkUrl(event.target.value)}
        onPressEnter={insertLink}
        placeholder="https://… or /sector/accountants-for-locum-doctors/"
      />
      <Flex justify="space-between" align="center">
        <Typography.Text type="secondary" style={{ fontSize: 11 }}>
          Internal links start with “/”.
        </Typography.Text>
        <Flex gap={6}>
          <Button size="small" onClick={() => setLinkOpen(false)}>
            Cancel
          </Button>
          <Button size="small" type="primary" onClick={insertLink}>
            Add link
          </Button>
        </Flex>
      </Flex>
    </Flex>
  )

  const renderHeading = (block: BlogHeadingBlock) => (
    <Flex vertical gap={6}>
      <Input
        size="large"
        value={block.text}
        placeholder="Section heading"
        style={{ fontWeight: 600 }}
        onChange={(event) => updateBlock({ ...block, text: event.target.value })}
      />
      <Typography.Text type="secondary" style={{ fontSize: 11 }}>
        Renders as &lt;h{block.level}&gt; with the anchor “
        {headingAnchor(block.text) || 'auto-generated'}”.
      </Typography.Text>
    </Flex>
  )

  const renderParagraph = (block: BlogParagraphBlock) => (
    <InlineEditor
      ref={(instance) => {
        editors.current[block.id] = instance
      }}
      value={block.html}
      onFocus={() => setActiveBlockId(block.id)}
      onChange={(html) => updateBlock({ ...block, html })}
      placeholder="Write a paragraph. Select text to make it bold, underlined, coloured or a link."
    />
  )

  const renderQuote = (block: BlogQuoteBlock) => (
    <Flex vertical gap={8}>
      <InlineEditor
        ref={(instance) => {
          editors.current[block.id] = instance
        }}
        value={block.html}
        onFocus={() => setActiveBlockId(block.id)}
        onChange={(html) => updateBlock({ ...block, html })}
        placeholder="Quoted text"
      />
      <Input
        value={block.cite}
        addonBefore="Source"
        placeholder="Optional attribution"
        onChange={(event) => updateBlock({ ...block, cite: event.target.value })}
      />
    </Flex>
  )

  const renderNote = (block: BlogNoteBlock) => (
    <Flex vertical gap={8}>
      <Flex gap={12} wrap align="center">
        <Input
          value={block.label}
          addonBefore="Label"
          placeholder="Key date"
          onChange={(event) => updateBlock({ ...block, label: event.target.value })}
          style={{ flex: 1, minWidth: 220 }}
        />
        <Flex align="center" gap={8}>
          <Switch
            size="small"
            checked={block.quiet}
            onChange={(checked) => updateBlock({ ...block, quiet: checked })}
          />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            Quiet style
          </Typography.Text>
        </Flex>
      </Flex>
      <InlineEditor
        ref={(instance) => {
          editors.current[block.id] = instance
        }}
        value={block.html}
        onFocus={() => setActiveBlockId(block.id)}
        onChange={(html) => updateBlock({ ...block, html })}
        placeholder="Callout text. Use bold for the dates and figures readers must not miss."
        minHeight={56}
      />
    </Flex>
  )

  const renderTable = (block: BlogTableBlock) => (
    <TableBlockEditor block={block} onChange={updateBlock} />
  )

  const renderBlockBody = (block: BlogBlock) => {
    switch (block.type) {
      case 'heading':
        return renderHeading(block)
      case 'paragraph':
        return renderParagraph(block)
      case 'quote':
        return renderQuote(block)
      case 'note':
        return renderNote(block)
      case 'table':
        return renderTable(block)
    }
  }

  return (
    <Flex vertical gap={12}>
      <Flex
        gap={6}
        wrap
        align="center"
        style={{
          border: `1px solid ${token.colorBorderSecondary}`,
          borderRadius: radii.md,
          padding: 8,
          background: token.colorFillQuaternary,
        }}
      >
        <Tooltip title="Bold">
          <Button
            size="small"
            type="text"
            icon={<BoldOutlined />}
            disabled={toolbarDisabled}
            onMouseDown={keepSelection}
            onClick={() => applyCommand('bold')}
          />
        </Tooltip>
        <Tooltip title="Underline">
          <Button
            size="small"
            type="text"
            icon={<UnderlineOutlined />}
            disabled={toolbarDisabled}
            onMouseDown={keepSelection}
            onClick={() => applyCommand('underline')}
          />
        </Tooltip>

        <span style={{ width: 1, height: 18, background: token.colorBorder }} />

        {textColorOptions.map((color) => (
          <Tooltip key={color.value} title={`${color.label} text`}>
            <button
              type="button"
              className="blog-color-swatch"
              aria-label={`Set text colour to ${color.label}`}
              style={{ background: color.value }}
              disabled={toolbarDisabled}
              onMouseDown={keepSelection}
              onClick={() => applyCommand('foreColor', color.value)}
            />
          </Tooltip>
        ))}
        <Tooltip title="Custom text colour">
          <input
            type="color"
            aria-label="Set a custom text colour"
            disabled={toolbarDisabled}
            onChange={(event) => applyCommand('foreColor', event.target.value)}
            style={{
              width: 26,
              height: 22,
              padding: 0,
              border: 'none',
              background: 'transparent',
              cursor: toolbarDisabled ? 'not-allowed' : 'pointer',
            }}
          />
        </Tooltip>

        <span style={{ width: 1, height: 18, background: token.colorBorder }} />

        <Popover
          open={linkOpen}
          onOpenChange={setLinkOpen}
          trigger="click"
          title="Add link"
          content={linkPopover}
        >
          <Button size="small" type="text" icon={<LinkOutlined />} disabled={toolbarDisabled}>
            Link
          </Button>
        </Popover>
        <Tooltip title="Remove link">
          <Button
            size="small"
            type="text"
            icon={<DisconnectOutlined />}
            disabled={toolbarDisabled}
            onMouseDown={keepSelection}
            onClick={() => applyCommand('unlink')}
          />
        </Tooltip>
        <Tooltip title="Clear formatting">
          <Button
            size="small"
            type="text"
            icon={<ClearOutlined />}
            disabled={toolbarDisabled}
            onMouseDown={keepSelection}
            onClick={() => applyCommand('removeFormat')}
          />
        </Tooltip>

        <Typography.Text
          type="secondary"
          style={{ fontSize: 11, marginLeft: 'auto', paddingInline: 4 }}
        >
          {activeInline
            ? 'Formatting the selected text'
            : 'Click into a paragraph, quote or note to format it'}
        </Typography.Text>
      </Flex>

      {blocks.length === 0 ? (
        <Flex
          vertical
          align="center"
          gap={4}
          style={{
            padding: 24,
            border: `1px dashed ${token.colorBorder}`,
            borderRadius: radii.md,
          }}
        >
          <Typography.Text strong>No content yet</Typography.Text>
          <Typography.Text type="secondary">
            Add a paragraph or heading below to start the article.
          </Typography.Text>
        </Flex>
      ) : null}

      {blocks.map((block, index) => {
        const active = block.id === activeBlockId
        return (
          <Flex
            key={block.id}
            vertical
            gap={8}
            className={`blog-editor-block${active ? ' blog-editor-block--active' : ''}`}
            style={{
              border: `1px solid ${token.colorBorderSecondary}`,
              borderRadius: radii.md,
              padding: 12,
              background: token.colorBgContainer,
            }}
            onClick={() => setActiveBlockId(block.id)}
          >
            <Flex justify="space-between" align="center" gap={8} wrap>
              <Flex align="center" gap={8} wrap>
                <Typography.Text
                  type="secondary"
                  style={{ fontSize: 11, letterSpacing: '.08em', textTransform: 'uppercase' }}
                >
                  {blockLabel(block)}
                </Typography.Text>
                {block.type === 'heading' ? (
                  <Segmented
                    size="small"
                    value={String(block.level)}
                    options={['2', '3', '4', '5']}
                    onChange={(value) =>
                      updateBlock({
                        ...block,
                        level: Number(value) as BlogHeadingLevel,
                      })
                    }
                    aria-label="Heading level"
                  />
                ) : null}
              </Flex>

              <Flex gap={0}>
                <Tooltip title="Move up">
                  <Button
                    size="small"
                    type="text"
                    icon={<ArrowUpOutlined />}
                    disabled={index === 0}
                    onClick={() => moveBlock(index, -1)}
                    aria-label="Move block up"
                  />
                </Tooltip>
                <Tooltip title="Move down">
                  <Button
                    size="small"
                    type="text"
                    icon={<ArrowDownOutlined />}
                    disabled={index === blocks.length - 1}
                    onClick={() => moveBlock(index, 1)}
                    aria-label="Move block down"
                  />
                </Tooltip>
                <Tooltip title="Remove block">
                  <Button
                    size="small"
                    type="text"
                    danger
                    icon={<DeleteOutlined />}
                    onClick={() => removeBlock(block.id)}
                    aria-label="Remove block"
                  />
                </Tooltip>
              </Flex>
            </Flex>

            {renderBlockBody(block)}
          </Flex>
        )
      })}

      <Flex
        vertical
        gap={8}
        style={{
          border: `1px dashed ${token.colorBorder}`,
          borderRadius: radii.md,
          padding: 12,
        }}
      >
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          Add a block
        </Typography.Text>
        <Flex gap={6} wrap>
          {blockPalette.map((entry) => (
            <Tooltip key={`${entry.type}-${entry.label}`} title={entry.hint}>
              <Button size="small" onClick={() => addBlock(entry)}>
                {entry.label}
              </Button>
            </Tooltip>
          ))}
        </Flex>
      </Flex>

      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {countWords(blocks)} words · about {readingTimeFor(blocks)} min read
      </Typography.Text>
    </Flex>
  )
}
