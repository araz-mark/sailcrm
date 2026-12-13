import { readingTimeFor, serializeBlocks } from '@/features/blogs/lib/blocks'
import type {
  BlogListParams,
  BlogListResult,
  BlogPost,
  BlogPostInput,
} from '@/features/blogs/types'

/**
 * In-memory blog store used while `VITE_USE_MOCK_API` is on. Both branches of
 * `api.ts` share the same response shapes, so switching to the backend is a
 * flag change plus the list-envelope adapter already present there.
 */

const LATENCY = 150

function delay<T>(value: T): Promise<T> {
  return new Promise((resolve) => {
    setTimeout(() => resolve(value), LATENCY)
  })
}

type SeedPost = Omit<BlogPost, 'contentHtml' | 'readingTime'>

const seeds: SeedPost[] = [
  {
    id: 'post-hmrc-locum-vat-2026',
    title: 'HMRC Locum Doctors VAT Changes 2026: What GPs Need to Know',
    slug: 'hmrc-locum-doctors-vat-2026',
    status: 'published',
    sector: 'medical-gp',
    author: 'Arham Jamal',
    excerpt:
      'HMRC is removing the VAT exemption for locum doctors from 1 May 2027. What the change means for GP locums, practices and NHS providers.',
    publishDate: '2026-11-12',
    coverImageUrl: 'https://www.sialaccountants.co.uk/assets/img/insights-hmrc-vat-locum-gps.webp',
    coverImageAlt: 'HMRC update 2026: VAT changes for locum GPs',
    metaTitle: 'HMRC Locum Doctors VAT Changes 2026 | SIAL Accountants',
    metaDescription:
      'HMRC is removing the VAT exemption for locum doctors from 1 May 2027. What the change means for GP locums, practices, NHS providers and staffing agencies.',
    canonicalUrl: 'https://www.sialaccountants.co.uk/hmrc-locum-doctors-vat-2026/',
    createdAt: '2026-11-10T09:15:00.000Z',
    updatedAt: '2026-11-12T08:40:00.000Z',
    blocks: [
      {
        id: 'seed-1-note',
        type: 'note',
        label: 'Key date',
        quiet: false,
        html: 'New rules are expected to take effect from <strong>1 May 2027</strong>. Until 30 April 2027 the existing VAT treatment continues.',
      },
      {
        id: 'seed-1-p1',
        type: 'paragraph',
        html: 'HMRC has announced significant changes to the VAT treatment of locum doctors, with new rules expected to take effect from <strong>1 May 2027</strong>. The changes could affect GP locums, NHS healthcare providers and medical staffing agencies.',
      },
      { id: 'seed-1-h1', type: 'heading', level: 2, text: 'What Are the New HMRC VAT Rules?' },
      {
        id: 'seed-1-p2',
        type: 'paragraph',
        html: 'Under the existing legislation, Item 5 of Group 7, Schedule 9 of the VAT Act 1994 provides a VAT exemption for the supply of a deputy for a registered medical practitioner.',
      },
      {
        id: 'seed-1-table',
        type: 'table',
        caption: 'Example invoice showing VAT on locum staffing services',
        hasHeader: true,
        columns: ['Description', 'Amount'],
        rows: [
          ['Locum staffing fee', '£1,500'],
          ['VAT at 20%', '£300'],
          ['Total invoice', '£1,800'],
        ],
      },
      { id: 'seed-1-h2', type: 'heading', level: 3, text: 'What should GP locums do?' },
      {
        id: 'seed-1-p3',
        type: 'paragraph',
        html: 'Review your locum contracts and invoices to establish whether you are providing medical-care services or supplying medical staff. <a href="/sector/accountants-for-locum-doctors/">Read our locum GP guide</a> for the wider tax picture.',
      },
      {
        id: 'seed-1-quote',
        type: 'quote',
        html: 'A contract describing the work as medical services does not, by itself, establish VAT exemption.',
        cite: 'Revenue and Customs Brief 14 (2026)',
      },
    ],
  },
  {
    id: 'post-budget-2026-dental',
    title: 'Autumn Budget 2026: What Dentists Need to Know',
    slug: 'autumn-budget-2026-dentists',
    status: 'draft',
    sector: 'dental',
    author: 'Usman Sial',
    excerpt:
      'What the 2026 Budget changes mean for practice owners, associates and dental associates working through limited companies.',
    publishDate: '2026-11-20',
    coverImageUrl: 'https://www.sialaccountants.co.uk/assets/img/insights-budget-2026-dental.webp',
    coverImageAlt: 'Autumn Budget 2026 summary for dental practices',
    metaTitle: 'Autumn Budget 2026 for Dentists | SIAL Accountants',
    metaDescription:
      'A plain-English summary of the Autumn Budget 2026 for dentists, dental associates and practice owners.',
    canonicalUrl: 'https://www.sialaccountants.co.uk/autumn-budget-2026-dentists/',
    createdAt: '2026-11-18T14:05:00.000Z',
    updatedAt: '2026-11-19T16:22:00.000Z',
    blocks: [
      {
        id: 'seed-2-p1',
        type: 'paragraph',
        html: 'The Autumn Budget 2026 introduced several changes that affect dental practice owners and associates. This draft collects the points we are still confirming with HMRC guidance.',
      },
      { id: 'seed-2-h1', type: 'heading', level: 2, text: 'Points to confirm before publishing' },
      {
        id: 'seed-2-p2',
        type: 'paragraph',
        html: 'Add the confirmed thresholds, the effective dates and a worked example table before this post is published.',
      },
    ],
  },
  {
    id: 'post-companies-house-verification',
    title: 'Companies House Identity Verification for Practice Owners',
    slug: 'companies-house-identity-verification',
    status: 'scheduled',
    sector: 'small-business',
    author: 'Waqar Ahmed',
    excerpt:
      'Company directors must verify their identity with Companies House. What practice owners need to do, and by when.',
    publishDate: '2026-12-02',
    coverImageUrl:
      'https://www.sialaccountants.co.uk/assets/img/insights-budget-2026-pharmacists.webp',
    coverImageAlt: 'Companies House identity verification',
    metaTitle: 'Companies House Identity Verification | SIAL Accountants',
    metaDescription:
      'Directors and PSCs must verify their identity with Companies House. A short guide for healthcare practice owners.',
    canonicalUrl: 'https://www.sialaccountants.co.uk/companies-house-identity-verification/',
    createdAt: '2026-11-14T10:00:00.000Z',
    updatedAt: '2026-11-17T11:30:00.000Z',
    blocks: [
      {
        id: 'seed-3-p1',
        type: 'paragraph',
        html: 'Identity verification becomes mandatory for directors and people with significant control. The process is handled through a Companies House account and needs a photo ID plus a recent address document.',
      },
      { id: 'seed-3-h1', type: 'heading', level: 2, text: 'Who needs to verify?' },
      {
        id: 'seed-3-p2',
        type: 'paragraph',
        html: 'Every director, and every person with significant control, must verify. Practice owners who act as both should only verify once.',
      },
      {
        id: 'seed-3-note',
        type: 'note',
        label: 'Allow time',
        quiet: true,
        html: 'Verification can take several days if the documents need review. Start before the confirmation statement is due.',
      },
    ],
  },
]

let posts: BlogPost[] = seeds.map((seed) => ({
  ...seed,
  readingTime: readingTimeFor(seed.blocks),
  contentHtml: serializeBlocks(seed.blocks),
}))

function timestamp(value: string | undefined): number {
  return value ? new Date(value).getTime() : 0
}

function comparePosts(a: BlogPost, b: BlogPost, field: string): number {
  switch (field) {
    case 'title':
      return a.title.localeCompare(b.title)
    case 'status':
      return a.status.localeCompare(b.status)
    case 'readingTime':
      return a.readingTime - b.readingTime
    case 'updatedAt':
      return timestamp(a.updatedAt) - timestamp(b.updatedAt)
    default:
      return timestamp(a.publishDate) - timestamp(b.publishDate)
  }
}

function sortPosts(items: BlogPost[], field: string, order: 'asc' | 'desc'): BlogPost[] {
  const direction = order === 'asc' ? 1 : -1
  return [...items].sort((a, b) => direction * comparePosts(a, b, field))
}

export async function mockListBlogs(params: BlogListParams): Promise<BlogListResult> {
  const search = params.search?.trim().toLowerCase()

  const filtered = posts.filter((post) => {
    if (params.status && params.status !== 'all' && post.status !== params.status) {
      return false
    }
    if (params.sector && params.sector !== 'all' && post.sector !== params.sector) {
      return false
    }
    if (!search) {
      return true
    }
    return [post.title, post.slug, post.excerpt, post.author].some((value) =>
      value.toLowerCase().includes(search),
    )
  })

  const sorted = sortPosts(filtered, params.sort ?? 'publishDate', params.order ?? 'desc')
  const page = params.page ?? 1
  const pageSize = params.pageSize ?? 10
  const start = (page - 1) * pageSize

  return delay({
    items: sorted.slice(start, start + pageSize),
    total: sorted.length,
    page,
    pageSize,
  })
}

export async function mockGetBlog(id: string): Promise<BlogPost> {
  const post = posts.find((candidate) => candidate.id === id)
  if (!post) {
    throw new Error('That blog post no longer exists')
  }
  return delay(post)
}

export async function mockCreateBlog(input: BlogPostInput): Promise<BlogPost> {
  if (posts.some((post) => post.slug === input.slug)) {
    throw new Error('A post with that slug already exists')
  }

  const now = new Date().toISOString()
  const post: BlogPost = {
    ...input,
    id: `post-${now}-${Math.random().toString(36).slice(2, 8)}`,
    readingTime: readingTimeFor(input.blocks),
    contentHtml: serializeBlocks(input.blocks),
    createdAt: now,
    updatedAt: now,
  }

  posts = [post, ...posts]
  return delay(post)
}

export async function mockUpdateBlog(id: string, input: BlogPostInput): Promise<BlogPost> {
  const index = posts.findIndex((post) => post.id === id)
  const existing = posts[index]
  if (!existing) {
    throw new Error('That blog post no longer exists')
  }
  if (posts.some((post) => post.id !== id && post.slug === input.slug)) {
    throw new Error('A post with that slug already exists')
  }

  const updated: BlogPost = {
    ...existing,
    ...input,
    readingTime: readingTimeFor(input.blocks),
    contentHtml: serializeBlocks(input.blocks),
    updatedAt: new Date().toISOString(),
  }

  posts = posts.map((post) => (post.id === id ? updated : post))
  return delay(updated)
}

export async function mockDeleteBlog(id: string): Promise<void> {
  posts = posts.filter((post) => post.id !== id)
  await delay(undefined)
}

/** Mock uploads return a data URL so the preview survives a reload. */
export function mockUploadCover(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(new Error('The image could not be read'))
    reader.readAsDataURL(file)
  })
}
