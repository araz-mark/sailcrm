import type {
  BlogBlock,
  BlogBlockType,
  BlogHeadingBlock,
  BlogHeadingLevel,
  BlogInlineBlock,
  BlogTableBlock,
} from '@/features/blogs/types'

/**
 * Block helpers: ids, serialization to the marketing site's article HTML and
 * the small derived values (reading time, anchors) the editor shows.
 *
 * `serializeBlocks` is the only place markup is produced, so the preview and
 * the `content_html` the backend stores can never drift apart.
 */

let blockSequence = 0

export function newBlockId(prefix = 'block'): string {
  blockSequence += 1
  const random =
    typeof globalThis.crypto?.randomUUID === 'function'
      ? globalThis.crypto.randomUUID().slice(0, 8)
      : Math.random().toString(36).slice(2, 10)
  return `${prefix}-${random}-${blockSequence}`
}

export function emptyTable(columns = 2, rows = 3): BlogTableBlock {
  return {
    id: newBlockId('table'),
    type: 'table',
    caption: '',
    hasHeader: true,
    columns: Array.from({ length: columns }, (_, index) =>
      index === 0 ? 'Description' : 'Amount',
    ),
    rows: Array.from({ length: rows }, () => Array.from({ length: columns }, () => '')),
  }
}

export function createBlock(type: BlogBlockType, level: BlogHeadingLevel = 2): BlogBlock {
  const id = newBlockId(type)
  switch (type) {
    case 'heading':
      return { id, type, level, text: '' }
    case 'paragraph':
      return { id, type, html: '' }
    case 'quote':
      return { id, type, html: '', cite: '' }
    case 'note':
      return { id, type, label: '', html: '', quiet: false }
    case 'table':
      return { ...emptyTable(), id }
  }
}

export function isInlineBlock(block: BlogBlock): block is BlogInlineBlock {
  return block.type === 'paragraph' || block.type === 'quote' || block.type === 'note'
}

export function headingAnchor(text: string): string {
  return slugifyTitle(text)
}

export function slugifyTitle(value: string): string {
  return value
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 80)
}

export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function sanitizeNode(node: Node): void {
  const children = Array.from(node.childNodes)
  for (const child of children) {
    if (child.nodeType === Node.TEXT_NODE) {
      continue
    }
    if (child.nodeType !== Node.ELEMENT_NODE) {
      child.remove()
      continue
    }

    const element = child as HTMLElement

    // The contenteditable can emit <div> for a new line; the article body
    // expects <br> inside a <p>.
    if (element.tagName === 'DIV' || element.tagName === 'P') {
      sanitizeNode(element)
      const fragment = document.createDocumentFragment()
      while (element.firstChild) {
        fragment.appendChild(element.firstChild)
      }
      fragment.appendChild(document.createElement('br'))
      element.replaceWith(fragment)
      continue
    }

    if (!ALLOWED_INLINE_TAGS.has(element.tagName)) {
      element.replaceWith(document.createTextNode(element.textContent ?? ''))
      continue
    }

    for (const attribute of Array.from(element.attributes)) {
      const name = attribute.name.toLowerCase()
      if (element.tagName === 'A' && name === 'href') {
        if (!SAFE_LINK_PATTERN.test(attribute.value.trim())) {
          element.removeAttribute('href')
        }
        continue
      }
      if (element.tagName === 'FONT' && name === 'color') {
        if (!/^#[0-9a-f]{3,8}$/i.test(attribute.value.trim())) {
          element.removeAttribute('color')
        }
        continue
      }
      if (element.tagName === 'SPAN' && name === 'style') {
        if (!/^color:\s*(#[0-9a-f]{3,8}|rgb\([^)]*\));?$/i.test(attribute.value.trim())) {
          element.removeAttribute('style')
        }
        continue
      }
      element.removeAttribute(attribute.name)
    }

    sanitizeNode(element)
  }
}

const ALLOWED_INLINE_TAGS = new Set(['B', 'STRONG', 'I', 'EM', 'U', 'S', 'A', 'BR', 'FONT', 'SPAN'])
const SAFE_LINK_PATTERN = /^(https?:\/\/|mailto:|tel:|\/|#)/i

/**
 * Keeps only the inline markup the toolbar can produce. Block HTML arrives
 * from `execCommand` while editing and from the backend when a saved post is
 * opened, so both paths pass through here before being rendered as markup.
 */
export function sanitizeInlineHtml(html: string): string {
  if (!html) {
    return ''
  }
  if (typeof document === 'undefined') {
    return html
  }

  const template = document.createElement('template')
  template.innerHTML = html
  sanitizeNode(template.content)
  return template.innerHTML
}

/** Text content of an inline-HTML fragment, used for counts and reading time. */
export function htmlToPlainText(html: string): string {
  return html
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/<\/(p|div|li|h[1-6])>/gi, ' ')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'")
    .replace(/\s+/g, ' ')
    .trim()
}

export function blockText(block: BlogBlock): string {
  switch (block.type) {
    case 'heading':
      return block.text
    case 'paragraph':
    case 'quote':
    case 'note':
      return htmlToPlainText(block.html)
    case 'table':
      return [block.caption, ...block.columns, ...block.rows.flat()].join(' ')
  }
}

export function blockHasContent(block: BlogBlock): boolean {
  return blockText(block).length > 0
}

export function countWords(blocks: BlogBlock[]): number {
  return blocks.map(blockText).join(' ').split(/\s+/).filter(Boolean).length
}

/** 220 words per minute, the figure the existing article page uses. */
export function readingTimeFor(blocks: BlogBlock[]): number {
  return Math.max(1, Math.round(countWords(blocks) / 220))
}

function serializeHeading(block: BlogHeadingBlock): string {
  const anchor = headingAnchor(block.text)
  const id = anchor ? ` id="${anchor}"` : ''
  return `<h${block.level}${id}>${escapeHtml(block.text)}</h${block.level}>`
}

function serializeTable(block: BlogTableBlock): string {
  const columns = block.columns.length > 0 ? block.columns : ['']
  const rows = block.rows.map((row) => columns.map((_, index) => row[index] ?? ''))

  const bodyRows = rows
    .map((row) =>
      [
        '      <tr>',
        ...row.map((value) => `        <td>${escapeHtml(value)}</td>`),
        '      </tr>',
      ].join('\n'),
    )
    .join('\n')

  const head = block.hasHeader
    ? [
        '    <thead>',
        '      <tr>',
        ...columns.map((value) => `        <th scope="col">${escapeHtml(value)}</th>`),
        '      </tr>',
        '    </thead>',
      ].join('\n')
    : ''

  const caption = block.caption.trim()
    ? [`    <caption class="sr-only">${escapeHtml(block.caption.trim())}</caption>`]
    : []

  return [
    '<div class="post-tablewrap">',
    '  <table class="post-table">',
    ...caption,
    ...(head ? [head] : []),
    '    <tbody>',
    bodyRows,
    '    </tbody>',
    '  </table>',
    '</div>',
  ].join('\n')
}

/**
 * Serializes blocks into the exact markup the article template styles:
 * `.post-table`, `.post-note`, `.post-note__label` and `#anchor` headings.
 */
export function serializeBlocks(blocks: BlogBlock[]): string {
  const chunks: string[] = []

  for (const block of blocks) {
    switch (block.type) {
      case 'heading':
        if (block.text.trim()) {
          chunks.push(serializeHeading(block))
        }
        break
      case 'paragraph':
        {
          const html = sanitizeInlineHtml(block.html)
          if (html.trim()) {
            chunks.push(`<p>${html}</p>`)
          }
        }
        break
      case 'quote':
        {
          const html = sanitizeInlineHtml(block.html)
          if (html.trim() || block.cite.trim()) {
            const cite = block.cite.trim()
              ? `\n  <cite>${escapeHtml(block.cite.trim())}</cite>`
              : ''
            chunks.push(`<blockquote class="post-quote">\n  <p>${html}</p>${cite}\n</blockquote>`)
          }
        }
        break
      case 'table':
        if (block.columns.length > 0) {
          chunks.push(serializeTable(block))
        }
        break
      case 'note':
        {
          const html = sanitizeInlineHtml(block.html)
          if (html.trim() || block.label.trim()) {
            const variant = block.quiet ? ' post-note--quiet' : ''
            chunks.push(
              [
                `<div class="post-note${variant}">`,
                `  <p class="post-note__label">${escapeHtml(block.label.trim() || 'Note')}</p>`,
                `  <p>${html}</p>`,
                '</div>',
              ].join('\n'),
            )
          }
        }
        break
    }
  }

  return chunks.join('\n\n')
}

/** The article page's "In this article" list, built from H2 blocks. */
export function tableOfContents(blocks: BlogBlock[]): { id: string; label: string }[] {
  return blocks
    .filter((block): block is BlogHeadingBlock => block.type === 'heading' && block.level === 2)
    .filter((block) => block.text.trim().length > 0)
    .map((block) => ({ id: headingAnchor(block.text), label: block.text.trim() }))
}
