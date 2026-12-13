/**
 * The only file a deployment needs to change to re-skin the product.
 * Everything else reads colours and naming from here (via `theme/`).
 */
export const brand = {
  appName: 'Sial Accountants CRM',
  shortName: 'Sial CRM',
  /** Brand accent (#38C2CB). Fills, borders and focus surfaces only. */
  primaryColor: '#38C2CB',
  /** Accent for text on white/light surfaces: 4.65:1, passes WCAG AA. */
  primaryTextColor: '#0B7A85',
  /** Label colour for glyphs on a `primaryColor` fill: 7.3:1. */
  onPrimaryColor: '#08262B',
  /** Full lockup for light surfaces (dark artwork). */
  logoUrl: '/SialLogo-Dark.png',
  /** Full lockup for dark surfaces (light artwork). */
  logoUrlDark: '/SialLogo-Light.png',
  /** Square mark used where the full lockup is too wide (collapsed sidebar, avatars). */
  logoMarkUrl: '/sial_logo.svg',
  supportEmail: 'support@aerosolar.example',
  favicon: '/sial_logo.svg',
} as const

export type Brand = typeof brand
