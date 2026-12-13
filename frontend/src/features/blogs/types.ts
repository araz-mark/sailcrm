import type { ListParams, Paginated } from '@/types/api'

/**
 * A blog post mirrors the row the website build reads from
 * `website/data/blog.json` (slug, meta_title, canonical, cover image,
 * `content_html`). The block list is the editable source of truth; the
 * backend stores `content_html` rendered from it by `serializeBlocks()`.
 */

/** Mirrors the `status` column. `scheduled` publishes on `publishDate`. */
export type BlogStatus = 'draft' | 'published' | 'scheduled'

/**
 * Sector slug stored on the post; labels live in `catalog.ts` so a new
 * sector is one entry there plus one option in the website filter.
 */
export type BlogSector =
  'medical-gp' | 'dental' | 'opticians' | 'pharmacists' | 'small-business' | 'property'

/** The design supports H2–H5; the post title is always the page's H1. */
export type BlogHeadingLevel = 2 | 3 | 4 | 5

export type BlogBlockType = 'heading' | 'paragraph' | 'quote' | 'table' | 'note'

export interface BlogHeadingBlock {
  id: string
  type: 'heading'
  level: BlogHeadingLevel
  text: string
}

/** `html` carries the inline formatting (bold, underline, colour, links). */
export interface BlogParagraphBlock {
  id: string
  type: 'paragraph'
  html: string
}

export interface BlogQuoteBlock {
  id: string
  type: 'quote'
  html: string
  cite: string
}

/**
 * Rendered as `div.post-tablewrap > table.post-table`, the table style used
 * by the article page. `columns[i]` is the header for `rows[*][i]`.
 */
export interface BlogTableBlock {
  id: string
  type: 'table'
  caption: string
  hasHeader: boolean
  columns: string[]
  rows: string[][]
}

/** Renders as `div.post-note` with a `p.post-note__label` heading. */
export interface BlogNoteBlock {
  id: string
  type: 'note'
  label: string
  html: string
  quiet: boolean
}

export type BlogBlock =
  BlogHeadingBlock | BlogParagraphBlock | BlogQuoteBlock | BlogTableBlock | BlogNoteBlock

/** Blocks whose text supports bold / underline / colour / links. */
export type BlogInlineBlock = BlogParagraphBlock | BlogQuoteBlock | BlogNoteBlock

export interface BlogPost {
  id: string
  title: string
  slug: string
  status: BlogStatus
  sector: BlogSector
  author: string
  excerpt: string
  readingTime: number
  /** ISO date (`YYYY-MM-DD`); also the scheduled publish date. */
  publishDate: string
  coverImageUrl: string
  coverImageAlt: string
  metaTitle: string
  metaDescription: string
  canonicalUrl: string
  blocks: BlogBlock[]
  /** Serialized `blocks`, stored for the website build. */
  contentHtml: string
  createdAt: string
  updatedAt: string
}

/** Fields the editor owns; ids, timestamps and `contentHtml` are derived. */
export type BlogPostInput = Omit<BlogPost, 'id' | 'createdAt' | 'updatedAt' | 'contentHtml'>

export interface BlogListParams extends ListParams {
  status?: BlogStatus | 'all'
  sector?: BlogSector | 'all'
}

export type BlogListResult = Paginated<BlogPost>
