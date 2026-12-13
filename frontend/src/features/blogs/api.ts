import { env } from '@/config/env'
import { readingTimeFor, serializeBlocks } from '@/features/blogs/lib/blocks'
import {
  mockCreateBlog,
  mockDeleteBlog,
  mockGetBlog,
  mockListBlogs,
  mockUpdateBlog,
  mockUploadCover,
} from '@/features/blogs/mock'
import type {
  BlogBlock,
  BlogListParams,
  BlogListResult,
  BlogPost,
  BlogPostInput,
  BlogSector,
  BlogStatus,
} from '@/features/blogs/types'
import { endpoints } from '@/lib/api/endpoints'
import { http } from '@/lib/api/http'

/**
 * Transport for the blog module. Mounted at `/api/v1/blogs` by the gateway;
 * `env.useMockApi` keeps the in-memory store available until the service and
 * `blogs` table land, exactly like the other CRM slices.
 *
 * Wire contract (FastAPI, snake_case before `http.ts` converts it):
 *   POST   /blogs              BlogPostInput -> BlogPost
 *   GET    /blogs?page&page_size&search&status&sector&sort&order
 *   GET    /blogs/{id}
 *   PATCH  /blogs/{id}         BlogPostInput -> BlogPost
 *   DELETE /blogs/{id}
 *   POST   /blogs/images       multipart `file` -> { url }
 * List pages use `{ items, meta: { page, page_size, total_items } }`, so the
 * adapter below maps `total_items` onto the frontend `total`.
 */

interface WireBlogPost {
  id: string
  title: string
  slug: string
  status: BlogStatus
  sector: BlogSector
  author?: string | null
  excerpt?: string | null
  readingTime?: number | null
  publishDate?: string | null
  coverImageUrl?: string | null
  coverImageAlt?: string | null
  metaTitle?: string | null
  metaDescription?: string | null
  canonicalUrl?: string | null
  blocks?: BlogBlock[] | null
  contentHtml?: string | null
  createdAt?: string | null
  updatedAt?: string | null
}

interface WireBlogPage {
  items: WireBlogPost[]
  meta: {
    page: number
    pageSize: number
    totalItems: number
  }
}

function toBlogPost(wire: WireBlogPost): BlogPost {
  const blocks = wire.blocks ?? []
  return {
    id: wire.id,
    title: wire.title,
    slug: wire.slug,
    status: wire.status,
    sector: wire.sector,
    author: wire.author ?? '',
    excerpt: wire.excerpt ?? '',
    readingTime: wire.readingTime ?? readingTimeFor(blocks),
    publishDate: wire.publishDate ?? '',
    coverImageUrl: wire.coverImageUrl ?? '',
    coverImageAlt: wire.coverImageAlt ?? '',
    metaTitle: wire.metaTitle ?? '',
    metaDescription: wire.metaDescription ?? '',
    canonicalUrl: wire.canonicalUrl ?? '',
    blocks,
    // A post saved before the block editor existed still has its HTML; when
    // both exist the block list wins, which is what the editor renders.
    contentHtml: wire.contentHtml || serializeBlocks(blocks),
    createdAt: wire.createdAt ?? '',
    updatedAt: wire.updatedAt ?? '',
  }
}

function toPayload(input: BlogPostInput) {
  const blocks = input.blocks
  return {
    title: input.title.trim(),
    slug: input.slug.trim(),
    status: input.status,
    sector: input.sector,
    author: input.author.trim(),
    excerpt: input.excerpt.trim(),
    readingTime: input.readingTime || readingTimeFor(blocks),
    publishDate: input.publishDate,
    coverImageUrl: input.coverImageUrl.trim() || undefined,
    coverImageAlt: input.coverImageAlt.trim(),
    metaTitle: input.metaTitle.trim(),
    metaDescription: input.metaDescription.trim(),
    canonicalUrl: input.canonicalUrl.trim(),
    blocks,
    contentHtml: serializeBlocks(blocks),
  }
}

export async function listBlogPosts(params: BlogListParams): Promise<BlogListResult> {
  if (env.useMockApi) {
    return mockListBlogs(params)
  }

  const page = await http.get<WireBlogPage>(endpoints.blogs.list, {
    params: {
      page: params.page ?? 1,
      pageSize: params.pageSize ?? 10,
      search: params.search,
      // 'all' is a UI-only value; omit the filter instead of sending it.
      status: params.status === 'all' ? undefined : params.status,
      sector: params.sector === 'all' ? undefined : params.sector,
      sort: params.sort,
      order: params.order,
    },
  })

  return {
    items: page.items.map(toBlogPost),
    total: page.meta.totalItems,
    page: page.meta.page,
    pageSize: page.meta.pageSize,
  }
}

export async function getBlogPost(id: string): Promise<BlogPost> {
  if (env.useMockApi) {
    return mockGetBlog(id)
  }

  return toBlogPost(await http.get<WireBlogPost>(endpoints.blogs.detail(id)))
}

export async function createBlogPost(input: BlogPostInput): Promise<BlogPost> {
  if (env.useMockApi) {
    return mockCreateBlog(input)
  }

  return toBlogPost(await http.post<WireBlogPost>(endpoints.blogs.create, toPayload(input)))
}

export async function updateBlogPost(id: string, input: BlogPostInput): Promise<BlogPost> {
  if (env.useMockApi) {
    return mockUpdateBlog(id, input)
  }

  return toBlogPost(await http.patch<WireBlogPost>(endpoints.blogs.update(id), toPayload(input)))
}

export async function deleteBlogPost(id: string): Promise<void> {
  if (env.useMockApi) {
    await mockDeleteBlog(id)
    return
  }

  await http.delete<void>(endpoints.blogs.remove(id))
}

/**
 * Cover upload. The editor keeps the returned URL on the draft; the site build
 * copies it into `/assets/img/` so the article page stays self-contained.
 */
export async function uploadBlogCover(file: File): Promise<string> {
  if (env.useMockApi) {
    return mockUploadCover(file)
  }

  const body = new FormData()
  body.append('file', file)

  const response = await http.post<{ url: string }>(endpoints.blogs.images, body, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return response.url
}
