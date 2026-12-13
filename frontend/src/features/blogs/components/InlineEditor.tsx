import '@/features/blogs/components/contentEditor.css'
import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react'
import type { ClipboardEvent, KeyboardEvent } from 'react'
import { sanitizeInlineHtml } from '@/features/blogs/lib/blocks'

export interface InlineEditorHandle {
  /** Runs a `document.execCommand` against the last selection in this block. */
  applyCommand: (command: string, value?: string) => void
  focus: () => void
}

interface InlineEditorProps {
  value: string
  onChange: (html: string) => void
  placeholder?: string
  onFocus?: () => void
  minHeight?: number
  ariaLabel?: string
}

/**
 * Small contenteditable used for paragraphs, quotes and notes.
 *
 * The DOM is the source of truth while typing: `value` is only written back
 * into the node when it differs, so the caret never jumps. Formatting goes
 * through `execCommand` (bold / underline / foreColor / createLink) because
 * the toolbar buttons would otherwise steal the selection — the last range
 * inside this block is saved on `selectionchange` and restored first.
 */
export const InlineEditor = forwardRef<InlineEditorHandle, InlineEditorProps>(function InlineEditor(
  { value, onChange, placeholder = 'Write…', onFocus, minHeight = 38, ariaLabel },
  ref,
) {
  const nodeRef = useRef<HTMLDivElement>(null)
  const savedRange = useRef<Range | null>(null)

  useEffect(() => {
    const node = nodeRef.current
    if (node && node.innerHTML !== value) {
      node.innerHTML = sanitizeInlineHtml(value)
    }
  }, [value])

  useEffect(() => {
    const handleSelection = () => {
      const node = nodeRef.current
      const selection = window.getSelection()
      if (!node || !selection || selection.rangeCount === 0) {
        return
      }
      const range = selection.getRangeAt(0)
      if (node.contains(range.commonAncestorContainer)) {
        savedRange.current = range.cloneRange()
      }
    }

    document.addEventListener('selectionchange', handleSelection)
    return () => document.removeEventListener('selectionchange', handleSelection)
  }, [])

  const sync = () => {
    const node = nodeRef.current
    if (node) {
      onChange(node.innerHTML)
    }
  }

  useImperativeHandle(
    ref,
    () => ({
      focus: () => nodeRef.current?.focus(),
      applyCommand: (command, commandValue) => {
        const node = nodeRef.current
        if (!node) {
          return
        }

        node.focus()
        const selection = window.getSelection()
        const range = savedRange.current
        if (selection && range && node.contains(range.commonAncestorContainer)) {
          selection.removeAllRanges()
          selection.addRange(range)
        }

        document.execCommand(command, false, commandValue)

        const next = window.getSelection()
        if (next && next.rangeCount > 0) {
          savedRange.current = next.getRangeAt(0).cloneRange()
        }
        sync()
      },
    }),
    // `sync` only reads the current node and the latest onChange.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [onChange],
  )

  const handlePaste = (event: ClipboardEvent<HTMLDivElement>) => {
    // Pasted web content would drag the site's CSS into the article; keep
    // plain text and let the editor apply its own markup.
    event.preventDefault()
    const text = event.clipboardData.getData('text/plain')
    if (!text) {
      return
    }
    text.split(/\r?\n/).forEach((line, index) => {
      if (index > 0) {
        document.execCommand('insertLineBreak')
      }
      if (line) {
        document.execCommand('insertText', false, line)
      }
    })
    sync()
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    // Enter inside a paragraph means a line break, not a new paragraph:
    // paragraphs are blocks the editor inserts explicitly.
    if (event.key === 'Enter') {
      event.preventDefault()
      document.execCommand('insertLineBreak')
      sync()
    }
  }

  return (
    <div
      ref={nodeRef}
      className="blog-inline-editor"
      data-inline-editor="true"
      data-placeholder={placeholder}
      contentEditable
      suppressContentEditableWarning
      role="textbox"
      aria-multiline
      aria-label={ariaLabel ?? placeholder}
      style={{ minHeight }}
      onFocus={onFocus}
      onInput={sync}
      onBlur={sync}
      onPaste={handlePaste}
      onKeyDown={handleKeyDown}
    />
  )
})
