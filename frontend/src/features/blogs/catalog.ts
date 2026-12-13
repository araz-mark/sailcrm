import type {
  BlogBlockType,
  BlogHeadingLevel,
  BlogSector,
  BlogStatus,
} from '@/features/blogs/types'

export interface Option<T extends string = string> {
  value: T
  label: string
}

/** Public site origin; the build writes blog URLs as `/<slug>/`. */
export const BLOG_SITE_URL = 'https://sial-accountants.co.uk'

export function blogPublicUrl(slug: string): string {
  return `${BLOG_SITE_URL}/${slug.trim().replace(/^\/+|\/+$/g, '')}/`
}

/** Lowercase, hyphenated, no leading/trailing/double hyphens. */
export const BLOG_SLUG_PATTERN = /^[a-z0-9]+(?:-[a-z0-9]+)*$/

export const blogSectorOptions: Option<BlogSector>[] = [
  { value: 'medical-gp', label: 'Medical / GPs' },
  { value: 'dental', label: 'Dental' },
  { value: 'opticians', label: 'Opticians' },
  { value: 'pharmacists', label: 'Pharmacists' },
  { value: 'small-business', label: 'Small business' },
  { value: 'property', label: 'Property & business' },
]

export const blogStatusOptions: Option<BlogStatus>[] = [
  { value: 'draft', label: 'Draft' },
  { value: 'published', label: 'Published' },
  { value: 'scheduled', label: 'Scheduled' },
]

export const blogStatusLabels: Record<BlogStatus, string> = {
  draft: 'Draft',
  published: 'Published',
  scheduled: 'Scheduled',
}

export function blogSectorLabel(value: string): string {
  return blogSectorOptions.find((option) => option.value === value)?.label ?? value
}

/**
 * Block palette offered under the content editor. The order is the order the
 * buttons appear in; headings first because most articles open with one.
 */
export interface BlockPaletteEntry {
  type: BlogBlockType
  level?: BlogHeadingLevel
  label: string
  hint: string
}

export const blockPalette: BlockPaletteEntry[] = [
  { type: 'heading', level: 2, label: 'H2', hint: 'Section heading' },
  { type: 'heading', level: 3, label: 'H3', hint: 'Sub-heading' },
  { type: 'heading', level: 4, label: 'H4', hint: 'Minor heading' },
  { type: 'heading', level: 5, label: 'H5', hint: 'Smallest heading' },
  { type: 'paragraph', label: 'P', hint: 'Paragraph' },
  { type: 'quote', label: 'Quote', hint: 'Pull quote' },
  { type: 'table', label: 'Table', hint: 'Data table' },
  { type: 'note', label: 'Note', hint: 'Key point callout' },
]

/**
 * Colours offered in the editor toolbar. They come from the website palette
 * so an article cannot invent a colour that clashes with the published page.
 */
export const textColorOptions: { value: string; label: string }[] = [
  { value: '#002352', label: 'Navy' },
  { value: '#0B7A85', label: 'Teal' },
  { value: '#5B7591', label: 'Slate' },
  { value: '#B42318', label: 'Red' },
]

/** Long-form SEO limits used by the counters and validation hints. */
export const seoLimits = {
  metaTitle: 70,
  metaDescription: 170,
  excerpt: 300,
} as const
