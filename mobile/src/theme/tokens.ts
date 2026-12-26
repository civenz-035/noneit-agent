export type ColorScheme = 'dark' | 'light';

export type ThemeColors = {
  bg: string;
  surface: string;
  surface2: string;
  surface3: string;
  border: string;
  borderSoft: string;
  borderStrong: string;
  text: string;
  textStrong: string;
  textSoft: string;
  muted: string;
  accent: string;
  accentInk: string;
  accentHover: string;
  ok: string;
  warn: string;
  warnStrong: string;
  danger: string;
  dangerStrong: string;
  info: string;
  live: string;
  liveText: string;
  liveBg: string;
  warnBg: string;
  dangerBg: string;
  codeBg: string;
  userBubble: string;
  userBubbleText: string;
  shadow: string;
  scrim: string;
};

// Mirrors the web design system tokens in web/css/app.css so the phone, the
// browser and the desktop app look like one product.
const dark: ThemeColors = {
  bg: '#0b0b0b',
  surface: '#151515',
  surface2: '#1a1a1a',
  surface3: '#202020',
  border: '#2a2a2a',
  borderSoft: '#1f1f1f',
  borderStrong: '#454545',
  text: '#ececec',
  textStrong: '#f6f6f6',
  textSoft: '#dcdcdc',
  muted: '#9a9a9a',
  accent: '#e6e6e6',
  accentInk: '#111111',
  accentHover: '#ffffff',
  ok: '#8fbf8f',
  warn: '#d9b26a',
  warnStrong: '#ffb020',
  danger: '#d97a7a',
  dangerStrong: '#ff6b6b',
  info: '#7aa7ff',
  live: '#2dd4bf',
  liveText: '#5eead4',
  liveBg: 'rgba(45, 212, 191, 0.12)',
  warnBg: 'rgba(217, 178, 106, 0.14)',
  dangerBg: 'rgba(217, 122, 122, 0.14)',
  codeBg: '#131313',
  userBubble: '#202020',
  userBubbleText: '#f6f6f6',
  shadow: 'rgba(0, 0, 0, 0.55)',
  scrim: 'rgba(0, 0, 0, 0.55)',
};

const light: ThemeColors = {
  bg: '#ffffff',
  surface: '#f6f6f7',
  surface2: '#efeff1',
  surface3: '#e6e6e9',
  border: '#e2e2e6',
  borderSoft: '#ededf0',
  borderStrong: '#bdbdc6',
  text: '#1c1c1e',
  textStrong: '#0a0a0b',
  textSoft: '#3a3a3e',
  muted: '#55555c',
  accent: '#1c1c1e',
  accentInk: '#ffffff',
  accentHover: '#33333a',
  ok: '#1f7a3f',
  warn: '#8a5a00',
  warnStrong: '#b45309',
  danger: '#b42318',
  dangerStrong: '#dc2626',
  info: '#2563eb',
  live: '#0d9488',
  liveText: '#0f766e',
  liveBg: 'rgba(13, 148, 136, 0.12)',
  warnBg: 'rgba(180, 83, 9, 0.10)',
  dangerBg: 'rgba(180, 35, 24, 0.08)',
  codeBg: '#f1f1f3',
  userBubble: '#1c1c1e',
  userBubbleText: '#ffffff',
  shadow: 'rgba(15, 15, 20, 0.14)',
  scrim: 'rgba(0, 0, 0, 0.32)',
};

export const palettes: Record<ColorScheme, ThemeColors> = { dark, light };

export const spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
} as const;

export const radius = {
  sm: 8,
  md: 12,
  lg: 16,
  pill: 999,
} as const;

export const fontSize = {
  xs: 12,
  sm: 13,
  base: 15,
  md: 17,
  lg: 20,
  xl: 26,
} as const;

export const lineHeight = {
  xs: 16,
  sm: 18,
  base: 22,
  md: 24,
  lg: 26,
  xl: 32,
} as const;

// Touch targets never go below 44 pt (Apple HIG) / 48 dp (Material).
export const touchTarget = 44;

export const shadows = {
  low: { shadowColor: '#000', shadowOpacity: 0.18, shadowRadius: 4, shadowOffset: { width: 0, height: 1 }, elevation: 2 },
  high: { shadowColor: '#000', shadowOpacity: 0.32, shadowRadius: 16, shadowOffset: { width: 0, height: 8 }, elevation: 8 },
} as const;
