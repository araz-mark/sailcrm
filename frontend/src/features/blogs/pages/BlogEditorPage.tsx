import { ArrowLeftOutlined, EyeOutlined, LinkOutlined, SaveOutlined } from '@ant-design/icons'
import {
  Alert,
  App as AntApp,
  Button,
  Card,
  Col,
  DatePicker,
  Flex,
  Input,
  InputNumber,
  Row,
  Select,
  Skeleton,
  Space,
  Typography,
  theme,
} from 'antd'
import dayjs from 'dayjs'
import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { uploadBlogCover } from '@/features/blogs/api'
import { BlogCoverField } from '@/features/blogs/components/BlogCoverField'
import { BlogPreview } from '@/features/blogs/components/BlogPreview'
import { ContentEditor } from '@/features/blogs/components/ContentEditor'
import {
  BLOG_SLUG_PATTERN,
  blogPublicUrl,
  blogSectorOptions,
  blogStatusOptions,
  seoLimits,
} from '@/features/blogs/catalog'
import { useBlogPost, useCreateBlogPost, useUpdateBlogPost } from '@/features/blogs/hooks'
import {
  blockHasContent,
  createBlock,
  readingTimeFor,
  slugifyTitle,
} from '@/features/blogs/lib/blocks'
import type { BlogPost, BlogPostInput, BlogSector, BlogStatus } from '@/features/blogs/types'
import { PageContainer } from '@/layouts/AppLayout/PageContainer'
import { getErrorMessage } from '@/lib/api/errors'
import { radii } from '@/theme/tokens'

function today(): string {
  return dayjs().format('YYYY-MM-DD')
}

function emptyDraft(): BlogPostInput {
  return {
    title: '',
    slug: '',
    status: 'draft',
    sector: 'medical-gp',
    author: '',
    excerpt: '',
    readingTime: 1,
    publishDate: today(),
    coverImageUrl: '',
    coverImageAlt: '',
    metaTitle: '',
    metaDescription: '',
    canonicalUrl: '',
    blocks: [createBlock('paragraph')],
  }
}

function fromPost(post: BlogPost): BlogPostInput {
  return {
    title: post.title,
    slug: post.slug,
    status: post.status,
    sector: post.sector,
    author: post.author,
    excerpt: post.excerpt,
    readingTime: post.readingTime,
    publishDate: post.publishDate || today(),
    coverImageUrl: post.coverImageUrl,
    coverImageAlt: post.coverImageAlt,
    metaTitle: post.metaTitle,
    metaDescription: post.metaDescription,
    canonicalUrl: post.canonicalUrl,
    blocks: post.blocks,
  }
}

/** Drafts may be incomplete; anything the public page renders must be filled. */
function validationError(draft: BlogPostInput): string | null {
  if (!draft.title.trim()) {
    return 'Add a title — it becomes the H1 on the article page'
  }
  if (!BLOG_SLUG_PATTERN.test(draft.slug.trim())) {
    return 'Use a lowercase URL slug, e.g. hmrc-locum-vat-2026'
  }
  if (draft.status === 'draft') {
    return null
  }

  if (!draft.excerpt.trim()) {
    return 'Add an excerpt — it appears on the Insights listing'
  }
  if (!draft.coverImageUrl) {
    return 'Upload a 980 × 980 main image'
  }
  if (!draft.coverImageAlt.trim()) {
    return 'Add alt text for the main image'
  }
  if (!draft.blocks.some(blockHasContent)) {
    return 'Add some article content before publishing'
  }
  if (!draft.metaTitle.trim()) {
    return 'Add a meta title for search results'
  }
  if (!draft.metaDescription.trim()) {
    return 'Add a meta description for search results'
  }
  if (draft.status === 'scheduled' && !draft.publishDate) {
    return 'Pick the date this post should publish'
  }
  return null
}

const statusHints: Record<BlogStatus, string> = {
  draft: 'Drafts stay in the CRM and are skipped by the site build.',
  published: 'Published posts appear on Insights and get their own /<slug>/ page.',
  scheduled: 'Publishes on the chosen date; until then the site build skips it.',
}

interface BlogEditorFormProps {
  id: string | undefined
  post: BlogPost | undefined
}

/**
 * Loads the post first, then hands a keyed form its starting values. The form
 * owns the draft, so the fields are seeded once per post rather than being
 * synchronised back from the query on every render.
 */
export default function BlogEditorPage() {
  const { id } = useParams<{ id: string }>()
  const isEdit = Boolean(id)
  const navigate = useNavigate()
  const postQuery = useBlogPost(id)

  if (isEdit && postQuery.isLoading) {
    return (
      <PageContainer title="Edit blog post">
        <Skeleton active paragraph={{ rows: 10 }} />
      </PageContainer>
    )
  }

  if (isEdit && postQuery.isError) {
    return (
      <PageContainer title="Edit blog post">
        <Alert
          type="error"
          showIcon
          message="This blog post could not be loaded"
          description={getErrorMessage(postQuery.error)}
          action={<Button onClick={() => navigate('/blogs')}>Back to blog</Button>}
        />
      </PageContainer>
    )
  }

  const post = postQuery.data
  return <BlogEditorForm key={post?.id ?? 'new'} id={id} post={post} />
}

function BlogEditorForm({ id, post }: BlogEditorFormProps) {
  const isEdit = Boolean(id)
  const navigate = useNavigate()
  const { message } = AntApp.useApp()
  const { token } = theme.useToken()

  const createMutation = useCreateBlogPost()
  const updateMutation = useUpdateBlogPost()

  const [draft, setDraft] = useState<BlogPostInput>(() => (post ? fromPost(post) : emptyDraft()))
  const [slugTouched, setSlugTouched] = useState(Boolean(post))
  const [canonicalTouched, setCanonicalTouched] = useState(Boolean(post?.canonicalUrl))
  const [uploadingCover, setUploadingCover] = useState(false)
  const [previewOpen, setPreviewOpen] = useState(false)

  const patch = (values: Partial<BlogPostInput>) => {
    setDraft((previous) => ({ ...previous, ...values }))
  }

  const handleTitleChange = (title: string) => {
    setDraft((previous) => {
      const slug = slugTouched ? previous.slug : slugifyTitle(title)
      return {
        ...previous,
        title,
        slug,
        canonicalUrl: canonicalTouched ? previous.canonicalUrl : slug ? blogPublicUrl(slug) : '',
      }
    })
  }

  const handleSlugChange = (value: string) => {
    setSlugTouched(true)
    const slug = value.toLowerCase().trim()
    setDraft((previous) => ({
      ...previous,
      slug,
      canonicalUrl: canonicalTouched ? previous.canonicalUrl : blogPublicUrl(slug),
    }))
  }

  const handleCoverUpload = async (file: File) => {
    setUploadingCover(true)
    try {
      const url = await uploadBlogCover(file)
      patch({ coverImageUrl: url })
      message.success('Cover image uploaded')
    } catch (error) {
      message.error(getErrorMessage(error))
    } finally {
      setUploadingCover(false)
    }
  }

  const handleSave = async () => {
    const error = validationError(draft)
    if (error) {
      message.error(error)
      return
    }

    const input: BlogPostInput = {
      ...draft,
      title: draft.title.trim(),
      slug: draft.slug.trim(),
      excerpt: draft.excerpt.trim(),
      author: draft.author.trim(),
      coverImageAlt: draft.coverImageAlt.trim(),
      metaTitle: draft.metaTitle.trim() || `${draft.title.trim()} | SIAL Accountants`,
      metaDescription: draft.metaDescription.trim() || draft.excerpt.trim(),
      canonicalUrl: draft.canonicalUrl.trim() || blogPublicUrl(draft.slug.trim()),
      readingTime: readingTimeFor(draft.blocks),
    }

    try {
      if (isEdit && id) {
        await updateMutation.mutateAsync({ id, input })
        message.success('Blog post updated')
      } else {
        await createMutation.mutateAsync(input)
        message.success('Blog post created')
        navigate('/blogs')
      }
    } catch (saveError) {
      message.error(getErrorMessage(saveError))
    }
  }

  const saving = createMutation.isPending || updateMutation.isPending
  const publicUrl = blogPublicUrl(draft.slug || 'your-slug')
  const searchTitle = draft.metaTitle || `${draft.title || 'Article title'} | SIAL Accountants`
  const searchDescription =
    draft.metaDescription || draft.excerpt || 'The search result description appears here.'
  const contentBlocks = draft.blocks.filter(blockHasContent).length

  return (
    <PageContainer
      title={isEdit ? 'Edit blog post' : 'New blog post'}
      subtitle="The title becomes the H1 on a navy hero; everything below is the article body."
      actions={
        <Space wrap>
          <Button icon={<ArrowLeftOutlined />} onClick={() => navigate('/blogs')}>
            Back
          </Button>
          <Button icon={<EyeOutlined />} onClick={() => setPreviewOpen(true)}>
            Preview
          </Button>
          {draft.status === 'published' && draft.slug ? (
            <Button
              icon={<LinkOutlined />}
              onClick={() => window.open(blogPublicUrl(draft.slug), '_blank', 'noopener')}
            >
              View live
            </Button>
          ) : null}
          <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={handleSave}>
            Save post
          </Button>
        </Space>
      }
    >
      <Row gutter={[16, 16]}>
        <Col xs={24} xl={17}>
          <Flex vertical gap={16}>
            <Card title="Post details">
              <Flex vertical gap={14}>
                <Flex vertical gap={4}>
                  <Typography.Text strong>Title (H1)</Typography.Text>
                  <Input
                    size="large"
                    value={draft.title}
                    onChange={(event) => handleTitleChange(event.target.value)}
                    placeholder="HMRC Locum Doctors VAT Changes 2026"
                    status={draft.title.trim() ? undefined : 'warning'}
                    maxLength={160}
                    showCount
                  />
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Appears on the theme-coloured hero. The design has no image behind the H1.
                  </Typography.Text>
                </Flex>

                <Flex vertical gap={4}>
                  <Typography.Text strong>Slug</Typography.Text>
                  <Input
                    value={draft.slug}
                    addonBefore="/"
                    addonAfter="/"
                    onChange={(event) => handleSlugChange(event.target.value)}
                    placeholder="hmrc-locum-vat-2026"
                    status={draft.slug && !BLOG_SLUG_PATTERN.test(draft.slug) ? 'error' : undefined}
                  />
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Lowercase words separated by hyphens. This is the article URL and cannot change
                    after publishing without a redirect.
                  </Typography.Text>
                </Flex>

                <Flex vertical gap={4}>
                  <Typography.Text strong>Excerpt</Typography.Text>
                  <Input.TextArea
                    value={draft.excerpt}
                    onChange={(event) => patch({ excerpt: event.target.value })}
                    placeholder="One or two sentences shown on the Insights listing and social cards."
                    autoSize={{ minRows: 2, maxRows: 4 }}
                    maxLength={seoLimits.excerpt}
                    showCount
                  />
                </Flex>
              </Flex>
            </Card>

            <Card title="Main image">
              <BlogCoverField
                imageUrl={draft.coverImageUrl}
                alt={draft.coverImageAlt}
                uploading={uploadingCover}
                onUpload={handleCoverUpload}
                onRemove={() => patch({ coverImageUrl: '' })}
                onAltChange={(value) => patch({ coverImageAlt: value })}
              />
            </Card>

            <Card
              title="Content"
              extra={
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {contentBlocks} {contentBlocks === 1 ? 'block' : 'blocks'}
                </Typography.Text>
              }
            >
              <ContentEditor blocks={draft.blocks} onChange={(blocks) => patch({ blocks })} />
            </Card>

            <Card title="SEO & metadata">
              <Flex vertical gap={14}>
                <Flex vertical gap={4}>
                  <Typography.Text strong>Meta title</Typography.Text>
                  <Input
                    value={draft.metaTitle}
                    onChange={(event) => patch({ metaTitle: event.target.value })}
                    placeholder="HMRC Locum Doctors VAT Changes 2026 | SIAL Accountants"
                    maxLength={seoLimits.metaTitle}
                    showCount
                  />
                </Flex>

                <Flex vertical gap={4}>
                  <Typography.Text strong>Meta description</Typography.Text>
                  <Input.TextArea
                    value={draft.metaDescription}
                    onChange={(event) => patch({ metaDescription: event.target.value })}
                    placeholder="What the change means for GP locums, practices and NHS providers."
                    autoSize={{ minRows: 2, maxRows: 4 }}
                    maxLength={seoLimits.metaDescription}
                    showCount
                  />
                </Flex>

                <Flex vertical gap={4}>
                  <Typography.Text strong>Canonical URL</Typography.Text>
                  <Input
                    value={draft.canonicalUrl}
                    onChange={(event) => {
                      setCanonicalTouched(true)
                      patch({ canonicalUrl: event.target.value })
                    }}
                    placeholder={publicUrl}
                    prefix={<LinkOutlined />}
                  />
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Defaults to {publicUrl}. Change it only when this article canonicalises to
                    another page.
                  </Typography.Text>
                </Flex>

                <Flex vertical gap={6}>
                  <Typography.Text strong>Search result preview</Typography.Text>
                  <Flex
                    vertical
                    gap={2}
                    style={{
                      border: `1px solid ${token.colorBorderSecondary}`,
                      borderRadius: radii.md,
                      padding: 12,
                      background: token.colorFillQuaternary,
                    }}
                  >
                    <Typography.Text style={{ color: '#1a0dab', fontSize: 16 }}>
                      {searchTitle}
                    </Typography.Text>
                    <Typography.Text style={{ color: '#4d5156', fontSize: 12 }}>
                      {publicUrl}
                    </Typography.Text>
                    <Typography.Text style={{ color: '#4d5156', fontSize: 13 }}>
                      {searchDescription}
                    </Typography.Text>
                  </Flex>
                </Flex>
              </Flex>
            </Card>
          </Flex>
        </Col>

        <Col xs={24} xl={7}>
          <Flex vertical gap={16}>
            <Card size="small" title="Publishing">
              <Flex vertical gap={12}>
                <Flex vertical gap={4}>
                  <Typography.Text strong>Status</Typography.Text>
                  <Select<BlogStatus>
                    value={draft.status}
                    onChange={(status) => patch({ status })}
                    options={blogStatusOptions}
                    style={{ width: '100%' }}
                  />
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {statusHints[draft.status]}
                  </Typography.Text>
                </Flex>

                <Flex vertical gap={4}>
                  <Typography.Text strong>
                    {draft.status === 'scheduled' ? 'Publish on' : 'Publish date'}
                  </Typography.Text>
                  <DatePicker
                    value={draft.publishDate ? dayjs(draft.publishDate) : null}
                    onChange={(date) =>
                      patch({ publishDate: date ? date.format('YYYY-MM-DD') : '' })
                    }
                    format="DD MMM YYYY"
                    allowClear={false}
                    style={{ width: '100%' }}
                  />
                </Flex>

                <Flex vertical gap={4}>
                  <Typography.Text strong>Sector</Typography.Text>
                  <Select<BlogSector>
                    value={draft.sector}
                    onChange={(sector) => patch({ sector })}
                    options={blogSectorOptions}
                    style={{ width: '100%' }}
                  />
                </Flex>

                <Flex vertical gap={4}>
                  <Typography.Text strong>Author</Typography.Text>
                  <Input
                    value={draft.author}
                    onChange={(event) => patch({ author: event.target.value })}
                    placeholder="e.g. Arham Jamal"
                  />
                </Flex>

                <Flex vertical gap={4}>
                  <Typography.Text strong>Reading time</Typography.Text>
                  <Space.Compact style={{ width: '100%' }}>
                    <InputNumber
                      value={draft.readingTime}
                      min={1}
                      max={120}
                      onChange={(value) => patch({ readingTime: Number(value) || 1 })}
                      addonAfter="min"
                      style={{ width: '100%' }}
                    />
                    <Button onClick={() => patch({ readingTime: readingTimeFor(draft.blocks) })}>
                      Auto
                    </Button>
                  </Space.Compact>
                </Flex>
              </Flex>
            </Card>

            <Card size="small" title="Public URL">
              <Flex vertical gap={6}>
                <Typography.Text copyable code style={{ fontSize: 12, wordBreak: 'break-all' }}>
                  {publicUrl}
                </Typography.Text>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  The website build writes this article to
                  <Typography.Text code style={{ fontSize: 11 }}>
                    {' '}
                    /{draft.slug || 'slug'}/
                  </Typography.Text>
                </Typography.Text>
              </Flex>
            </Card>
          </Flex>
        </Col>
      </Row>

      <BlogPreview open={previewOpen} post={draft} onClose={() => setPreviewOpen(false)} />
    </PageContainer>
  )
}
