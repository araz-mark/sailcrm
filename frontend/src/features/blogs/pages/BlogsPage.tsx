import {
  DeleteOutlined,
  EditOutlined,
  LinkOutlined,
  PictureOutlined,
  PlusOutlined,
} from '@ant-design/icons'
import { App as AntApp, Button, Flex, Space, Tooltip, Typography, theme } from 'antd'
import type { TableProps } from 'antd'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ConfirmDelete } from '@/components/ui/ConfirmDelete'
import { DataTable } from '@/components/ui/DataTable'
import { EmptyState } from '@/components/ui/EmptyState'
import { StatusTag } from '@/components/ui/StatusTag'
import { BlogFilters } from '@/features/blogs/components/BlogFilters'
import { blogPublicUrl, blogSectorLabel } from '@/features/blogs/catalog'
import { useBlogPosts, useDeleteBlogPost } from '@/features/blogs/hooks'
import type { BlogPost, BlogSector, BlogStatus } from '@/features/blogs/types'
import { PageContainer } from '@/layouts/AppLayout/PageContainer'
import { getErrorMessage } from '@/lib/api/errors'
import { useDebouncedValue } from '@/lib/hooks/useDebouncedValue'
import { formatDate, formatRelative } from '@/lib/utils/format'
import { radii } from '@/theme/tokens'

type Columns<T> = NonNullable<TableProps<T>['columns']>

const PAGE_SIZE_DEFAULT = 10

export default function BlogsPage() {
  const navigate = useNavigate()
  const { message } = AntApp.useApp()
  const { token } = theme.useToken()

  const [search, setSearch] = useState('')
  const [status, setStatus] = useState<BlogStatus | 'all'>('all')
  const [sector, setSector] = useState<BlogSector | 'all'>('all')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(PAGE_SIZE_DEFAULT)
  const [sort, setSort] = useState<{ field: string; order: 'asc' | 'desc' }>({
    field: 'publishDate',
    order: 'desc',
  })

  const debouncedSearch = useDebouncedValue(search)

  const postsQuery = useBlogPosts({
    page,
    pageSize,
    search: debouncedSearch || undefined,
    status,
    sector,
    sort: sort.field,
    order: sort.order,
  })
  const deleteMutation = useDeleteBlogPost()

  const handleDelete = async (post: BlogPost) => {
    try {
      await deleteMutation.mutateAsync(post.id)
      message.success('Blog post deleted')
    } catch (error) {
      message.error(getErrorMessage(error))
    }
  }

  const handleReset = () => {
    setSearch('')
    setStatus('all')
    setSector('all')
    setPage(1)
  }

  const columns: Columns<BlogPost> = [
    {
      title: 'Article',
      dataIndex: 'title',
      key: 'title',
      sorter: true,
      sortOrder: sort.field === 'title' ? (sort.order === 'asc' ? 'ascend' : 'descend') : null,
      render: (_value, record) => (
        <Flex gap={12} align="center" style={{ minWidth: 340 }}>
          <div
            style={{
              width: 56,
              height: 56,
              borderRadius: radii.sm,
              overflow: 'hidden',
              flexShrink: 0,
              background: token.colorFillQuaternary,
              display: 'grid',
              placeItems: 'center',
              color: token.colorTextTertiary,
            }}
          >
            {record.coverImageUrl ? (
              <img
                src={record.coverImageUrl}
                alt=""
                style={{ width: '100%', height: '100%', objectFit: 'cover' }}
              />
            ) : (
              <PictureOutlined />
            )}
          </div>
          <Flex vertical gap={2} style={{ minWidth: 0 }}>
            <Typography.Text strong ellipsis={{ tooltip: record.title }}>
              {record.title || 'Untitled post'}
            </Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12 }} ellipsis>
              /{record.slug || 'no-slug'}/
            </Typography.Text>
          </Flex>
        </Flex>
      ),
    },
    {
      title: 'Sector',
      dataIndex: 'sector',
      key: 'sector',
      width: 160,
      render: (value: BlogSector) => blogSectorLabel(value),
    },
    {
      title: 'Status',
      dataIndex: 'status',
      key: 'status',
      width: 120,
      sorter: true,
      sortOrder: sort.field === 'status' ? (sort.order === 'asc' ? 'ascend' : 'descend') : null,
      render: (value: BlogStatus) => <StatusTag status={value} />,
    },
    {
      title: 'Author',
      dataIndex: 'author',
      key: 'author',
      width: 150,
      render: (value: string) => value || '—',
    },
    {
      title: 'Publish date',
      dataIndex: 'publishDate',
      key: 'publishDate',
      width: 140,
      sorter: true,
      sortOrder:
        sort.field === 'publishDate' ? (sort.order === 'asc' ? 'ascend' : 'descend') : null,
      render: (value: string) => formatDate(value),
    },
    {
      title: 'Updated',
      dataIndex: 'updatedAt',
      key: 'updatedAt',
      width: 130,
      sorter: true,
      sortOrder: sort.field === 'updatedAt' ? (sort.order === 'asc' ? 'ascend' : 'descend') : null,
      render: (value: string) => (
        <Typography.Text type="secondary">{formatRelative(value)}</Typography.Text>
      ),
    },
    {
      title: '',
      key: 'actions',
      width: 235,
      align: 'right',
      render: (_value, record) => (
        <Space size={0}>
          <Button
            type="text"
            icon={<EditOutlined />}
            onClick={() => navigate(`/blogs/${record.id}/edit`)}
          >
            Edit
          </Button>
          <Tooltip
            title={record.status === 'published' ? 'Open the live article' : 'Publish to view live'}
          >
            <Button
              type="text"
              icon={<LinkOutlined />}
              disabled={record.status !== 'published' || !record.slug}
              onClick={() => window.open(blogPublicUrl(record.slug), '_blank', 'noopener')}
            >
              View
            </Button>
          </Tooltip>
          <ConfirmDelete
            title={`Delete "${record.title || 'this post'}"?`}
            description="The article is removed from the Insights page on the next site build."
            onConfirm={() => handleDelete(record)}
          >
            <Button type="text" danger icon={<DeleteOutlined />}>
              Delete
            </Button>
          </ConfirmDelete>
        </Space>
      ),
    },
  ]

  return (
    <PageContainer
      title="Blog"
      subtitle="Articles published to the Insights page. Each post has its own page at /<slug>/ with the article design."
      actions={
        <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/blogs/new')}>
          New blog post
        </Button>
      }
    >
      <DataTable<BlogPost>
        columns={columns}
        data={postsQuery.data?.items}
        loading={postsQuery.isFetching}
        total={postsQuery.data?.total}
        page={page}
        pageSize={pageSize}
        onPageChange={(nextPage, nextPageSize) => {
          setPage(nextPage)
          setPageSize(nextPageSize)
        }}
        onSortChange={(field, order) => {
          setSort({ field, order })
          setPage(1)
        }}
        rowKey="id"
        toolbar={
          <BlogFilters
            search={search}
            onSearchChange={(value) => {
              setSearch(value)
              setPage(1)
            }}
            status={status}
            onStatusChange={(value) => {
              setStatus(value)
              setPage(1)
            }}
            sector={sector}
            onSectorChange={(value) => {
              setSector(value)
              setPage(1)
            }}
            onReset={handleReset}
            resetDisabled={search.length === 0 && status === 'all' && sector === 'all'}
            extra={
              <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/blogs/new')}>
                New blog post
              </Button>
            }
          />
        }
        empty={
          <EmptyState
            title="No blog posts yet"
            description="Write the first article for the Insights page. Drafts stay off the public site until published."
            action={
              <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/blogs/new')}>
                New blog post
              </Button>
            }
          />
        }
      />
    </PageContainer>
  )
}
