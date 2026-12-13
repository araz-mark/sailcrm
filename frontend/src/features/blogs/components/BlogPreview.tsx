import '@/features/blogs/components/blogPreview.css'
import { Drawer, Flex, Typography } from 'antd'
import { blogPublicUrl, blogSectorLabel } from '@/features/blogs/catalog'
import { serializeBlocks } from '@/features/blogs/lib/blocks'
import type { BlogPostInput } from '@/features/blogs/types'
import { formatDate } from '@/lib/utils/format'

interface BlogPreviewProps {
  open: boolean
  post: BlogPostInput
  onClose: () => void
}

const EMPTY = '—'

/**
 * Renders the draft exactly as the article template will: same classes,
 * same order (hero, main image, notes and tables inside the body).
 */
export function BlogPreview({ open, post, onClose }: BlogPreviewProps) {
  const contentHtml = serializeBlocks(post.blocks)
  const canonical = post.canonicalUrl || blogPublicUrl(post.slug || 'slug')

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width={900}
      title="Article preview"
      styles={{ body: { padding: 0 } }}
    >
      <article className="blog-preview">
        <header className="blog-preview__hero">
          <nav className="blog-preview__breadcrumb" aria-label="Breadcrumb">
            <span>Home</span>
            <span aria-hidden="true">/</span>
            <span>Insights</span>
            <span aria-hidden="true">/</span>
            <span>{blogSectorLabel(post.sector)}</span>
          </nav>
          <p className="blog-preview__pill">{blogSectorLabel(post.sector)}</p>
          <h1>{post.title.trim() || 'Untitled article'}</h1>
          <p className="blog-preview__meta">
            <span>{post.publishDate ? formatDate(post.publishDate) : 'No date set'}</span>
            <i aria-hidden="true" />
            <span>{post.readingTime || 1} min read</span>
            <i aria-hidden="true" />
            <span>Written by {post.author.trim() || 'SIAL Accountants'}</span>
          </p>
        </header>

        <div className="blog-preview__body">
          {post.coverImageUrl ? (
            <figure className="blog-preview__figure">
              <img
                src={post.coverImageUrl}
                alt={post.coverImageAlt || post.title}
                width={980}
                height={980}
              />
            </figure>
          ) : null}

          {contentHtml ? (
            // Built by `serializeBlocks`, which escapes text and sanitizes
            // the inline formatting before it reaches this point.
            <div dangerouslySetInnerHTML={{ __html: contentHtml }} />
          ) : (
            <p className="blog-preview__empty">No content yet. Add blocks to the article body.</p>
          )}

          <Flex vertical gap={2} style={{ marginTop: 32 }}>
            <Typography.Text
              style={{
                fontSize: 11,
                letterSpacing: '.08em',
                textTransform: 'uppercase',
                color: '#667085',
              }}
            >
              Canonical URL
            </Typography.Text>
            <Typography.Text style={{ fontSize: 12, color: '#475467' }}>
              {canonical || EMPTY}
            </Typography.Text>
          </Flex>
        </div>
      </article>
    </Drawer>
  )
}
