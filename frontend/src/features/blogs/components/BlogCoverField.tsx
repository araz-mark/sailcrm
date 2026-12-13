import { DeleteOutlined, PictureOutlined } from '@ant-design/icons'
import { App as AntApp, Button, Flex, Input, Typography, Upload, theme } from 'antd'
import type { UploadProps } from 'antd'
import { radii } from '@/theme/tokens'

interface BlogCoverFieldProps {
  imageUrl: string
  alt: string
  uploading?: boolean
  onUpload: (file: File) => void
  onRemove: () => void
  onAltChange: (value: string) => void
}

const MAX_BYTES = 5 * 1024 * 1024

/**
 * 980 × 980 cover image. The site build renders it inside `figure.post-figure`,
 * so the field insists on a square crop warning rather than a hard failure —
 * editors can still upload while they find the right asset.
 */
export function BlogCoverField({
  imageUrl,
  alt,
  uploading = false,
  onUpload,
  onRemove,
  onAltChange,
}: BlogCoverFieldProps) {
  const { token } = theme.useToken()
  const { message } = AntApp.useApp()

  const beforeUpload: UploadProps['beforeUpload'] = (file) => {
    if (!file.type.startsWith('image/')) {
      message.error('Choose a PNG, JPG or WebP image')
      return Upload.LIST_IGNORE
    }
    if (file.size > MAX_BYTES) {
      message.error('Keep the image under 5 MB')
      return Upload.LIST_IGNORE
    }

    // Warn, do not block: the CSS crops to a square either way.
    const objectUrl = URL.createObjectURL(file)
    const probe = new Image()
    probe.onload = () => {
      if (probe.width !== probe.height) {
        message.warning(
          `That image is ${probe.width} × ${probe.height}. The design expects a 980 × 980 square.`,
        )
      }
      URL.revokeObjectURL(objectUrl)
    }
    probe.onerror = () => URL.revokeObjectURL(objectUrl)
    probe.src = objectUrl

    onUpload(file)
    return Upload.LIST_IGNORE
  }

  return (
    <Flex vertical gap={12}>
      <Flex gap={16} align="flex-start" wrap>
        <div
          style={{
            width: 196,
            height: 196,
            borderRadius: radii.md,
            overflow: 'hidden',
            flexShrink: 0,
            background: token.colorFillQuaternary,
            display: 'grid',
            placeItems: 'center',
            border: `1px dashed ${token.colorBorder}`,
          }}
        >
          {imageUrl ? (
            <img
              src={imageUrl}
              alt={alt || 'Cover preview'}
              style={{ width: '100%', height: '100%', objectFit: 'cover' }}
            />
          ) : (
            <Flex vertical align="center" gap={6} style={{ color: token.colorTextTertiary }}>
              <PictureOutlined style={{ fontSize: 26 }} />
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                980 × 980
              </Typography.Text>
            </Flex>
          )}
        </div>

        <Flex vertical gap={8} style={{ flex: 1, minWidth: 220 }}>
          <Typography.Text strong>Main image</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            Square, 980 × 980 pixels, shown above the article and in the Insights card. It is also
            used as the Open Graph image.
          </Typography.Text>

          <Flex gap={8} wrap>
            <Upload
              accept="image/png,image/jpeg,image/webp"
              showUploadList={false}
              beforeUpload={beforeUpload}
              disabled={uploading}
            >
              <Button icon={<PictureOutlined />} loading={uploading}>
                {imageUrl ? 'Replace image' : 'Upload image'}
              </Button>
            </Upload>
            {imageUrl ? (
              <Button danger icon={<DeleteOutlined />} onClick={onRemove} disabled={uploading}>
                Remove
              </Button>
            ) : null}
          </Flex>
        </Flex>
      </Flex>

      <Input
        value={alt}
        onChange={(event) => onAltChange(event.target.value)}
        placeholder="Alt text — describe the image for screen readers and search engines"
        maxLength={160}
        showCount
        aria-label="Cover image alt text"
      />
    </Flex>
  )
}
