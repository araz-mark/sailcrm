import { theme as antdThemeApi } from 'antd'
import type { ThemeConfig } from 'antd'
import { brand } from '@/theme/brand'
import { palette, radii, typography } from '@/theme/tokens'

export type ThemeMode = 'light' | 'dark'

/**
 * Builds the Ant Design theme from brand + raw tokens so a single brand file
 * re-skins the whole UI. Kept as a factory (not a constant) so dark mode and
 * runtime brand switching stay possible.
 */
export function createAntdTheme(mode: ThemeMode = 'light'): ThemeConfig {
  const isDark = mode === 'dark'

  // #38C2CB is a light accent: it reads as a fill, border or tint, not as text
  // on a light surface and not behind a white glyph. Rules that put text *on*
  // the accent, or draw text *in* the accent, use one of these two instead of
  // `brand.primaryColor` so the UI stays legible.
  const primaryText = isDark ? '#7FDCE3' : brand.primaryTextColor
  const primaryTint = isDark ? 'rgba(56, 194, 203, 0.24)' : palette.brand50

  return {
    algorithm: isDark ? antdThemeApi.darkAlgorithm : antdThemeApi.defaultAlgorithm,
    token: {
      colorPrimary: brand.primaryColor,
      colorLink: primaryText,
      colorInfo: primaryText,
      colorSuccess: palette.success,
      colorWarning: palette.warning,
      colorError: palette.error,
      colorText: isDark ? palette.gray100 : palette.gray900,
      colorTextSecondary: isDark ? palette.gray400 : palette.gray500,
      colorBorder: isDark ? '#3A3A40' : palette.gray200,
      colorBorderSecondary: isDark ? '#2E2E33' : palette.gray100,
      colorBgLayout: isDark ? '#141414' : palette.canvas,
      colorBgContainer: isDark ? '#1D1D1F' : palette.white,
      borderRadius: radii.md,
      borderRadiusLG: radii.lg,
      borderRadiusSM: radii.sm,
      controlHeight: 34,
      fontSize: typography.baseSize,
      fontFamily: typography.fontFamily,
      fontWeightStrong: typography.headingWeight,
      fontSizeHeading1: 26,
      fontSizeHeading2: 21,
      fontSizeHeading3: typography.size.pageTitle,
      fontSizeHeading4: typography.size.bodyStrong,
      fontSizeHeading5: typography.size.body,
      lineHeight: 1.45,
      wireframe: false,
    },
    components: {
      Layout: {
        headerBg: isDark ? '#1D1D1F' : palette.white,
        headerHeight: 56,
        headerPadding: '0 20px',
        siderBg: isDark ? '#1D1D1F' : palette.white,
        bodyBg: isDark ? '#141414' : palette.canvas,
      },
      Menu: {
        itemBg: 'transparent',
        subMenuItemBg: 'transparent',
        itemSelectedBg: primaryTint,
        itemSelectedColor: primaryText,
        itemBorderRadius: radii.md,
        itemHeight: 36,
        itemMarginInline: 10,
        iconSize: 16,
      },
      Button: {
        controlHeight: 34,
        borderRadius: radii.md,
        primaryColor: brand.onPrimaryColor,
        primaryShadow: 'none',
        defaultShadow: 'none',
      },
      Pagination: {
        itemActiveColor: primaryText,
        itemActiveColorHover: primaryText,
      },
      Tabs: {
        itemSelectedColor: primaryText,
      },
      Table: {
        headerBg: isDark ? '#232326' : palette.tableHeader,
        headerColor: isDark ? palette.gray400 : palette.gray500,
        headerSplitColor: 'transparent',
        headerBorderRadius: radii.sm,
        rowHoverBg: isDark ? '#232326' : palette.gray50,
        cellPaddingBlock: 9,
        cellPaddingInline: 12,
        borderColor: isDark ? '#2E2E33' : palette.gray200,
      },
      Card: {
        bodyPadding: 20,
        headerFontSize: typography.size.bodyStrong,
      },
      Input: {
        controlHeight: 34,
        borderRadius: radii.md,
      },
      Select: {
        controlHeight: 34,
        borderRadius: radii.md,
      },
      Drawer: {
        paddingLG: 20,
      },
      Tag: {
        borderRadiusSM: 6,
      },
    },
  }
}

export const antdTheme = createAntdTheme('light')
