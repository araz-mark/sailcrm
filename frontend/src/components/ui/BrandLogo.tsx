import type { CSSProperties } from 'react'
import { useUiStore } from '@/store/uiStore'
import { brand } from '@/theme/brand'

interface BrandLogoProps {
  /** `mark` is the square icon (collapsed rail, avatars); `lockup` is the full wordmark. */
  variant?: 'lockup' | 'mark'
  height?: number
  style?: CSSProperties
}

/**
 * Picks the right brand asset for the current surface: light artwork on dark
 * themes, dark artwork on light themes, and the square mark where the full
 * lockup does not fit.
 */
export function BrandLogo({ variant = 'lockup', height = 56, style }: BrandLogoProps) {
  const themeMode = useUiStore((state) => state.themeMode)
  const isMark = variant === 'mark'
  const src = isMark ? brand.logoMarkUrl : themeMode === 'dark' ? brand.logoUrlDark : brand.logoUrl

  return (
    <img
      src={src}
      alt={isMark ? '' : brand.appName}
      onError={(event) => {
        // Keep a visible logo when a surface variant has not been deployed yet.
        const image = event.currentTarget
        if (!image.src.endsWith(brand.logoUrl)) {
          image.src = brand.logoUrl
        }
      }}
      style={{ height, width: 'auto', maxWidth: '100%', ...style }}
    />
  )
}
