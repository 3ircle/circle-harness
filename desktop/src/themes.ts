import type { ThemeId } from './types';

export interface ThemeMeta {
  id: ThemeId;
  name: string;
  englishName: string;
  description: string;
  colorScheme: 'dark' | 'light';
  titleBarColor: string;
  titleBarSymbolColor: string;
  preview: {
    canvas: string;
    sidebar: string;
    topbar: string;
    surface: string;
    accent: string;
    text: string;
  };
}

export const THEME_LIST: ThemeMeta[] = [
  {
    id: 'claude',
    name: 'کلاسیک گرم',
    englishName: 'Warm Charcoal',
    description: 'تم پیش‌فرض زغالی گرم با رنگ تاکیدی نارنجی',
    colorScheme: 'dark',
    titleBarColor: '#262624',
    titleBarSymbolColor: '#a8a69e',
    preview: {
      canvas: '#262624',
      sidebar: '#1f1e1d',
      topbar: '#262624',
      surface: '#30302e',
      accent: '#d97757',
      text: '#eceae4',
    },
  },
  {
    id: 'obsidian',
    name: 'مشکی خالص',
    englishName: 'Obsidian OLED',
    description: 'پس‌زمینه مشکی مطلق با نوارهای دودی و کنتراست مونوکروم',
    colorScheme: 'dark',
    titleBarColor: '#111111',
    titleBarSymbolColor: '#a1a1aa',
    preview: {
      canvas: '#000000',
      sidebar: '#111111',
      topbar: '#111111',
      surface: '#161616',
      accent: '#f4f4f5',
      text: '#f2f2f3',
    },
  },
  {
    id: 'midnight',
    name: 'آبی نیمه‌شب',
    englishName: 'Midnight Slate',
    description: 'تم تیره سرمه‌ای با رنگ تاکیدی آبی آسمانی',
    colorScheme: 'dark',
    titleBarColor: '#0b111e',
    titleBarSymbolColor: '#94a3b8',
    preview: {
      canvas: '#0d1321',
      sidebar: '#090e1a',
      topbar: '#0b111e',
      surface: '#162033',
      accent: '#38bdf8',
      text: '#e2e8f0',
    },
  },
  {
    id: 'light',
    name: 'روشن',
    englishName: 'Warm Paper',
    description: 'تم روشن و خوانا با پس‌زمینه کاغذی و متن تیره',
    colorScheme: 'light',
    titleBarColor: '#efede8',
    titleBarSymbolColor: '#57554f',
    preview: {
      canvas: '#f7f6f2',
      sidebar: '#efede8',
      topbar: '#efede8',
      surface: '#ffffff',
      accent: '#c8603e',
      text: '#1f1e1b',
    },
  },
];

export const THEME_META: Record<ThemeId, ThemeMeta> = THEME_LIST.reduce(
  (acc, item) => {
    acc[item.id] = item;
    return acc;
  },
  {} as Record<ThemeId, ThemeMeta>
);

export function normalizeTheme(raw?: string | null): ThemeId {
  if (raw === 'obsidian' || raw === 'midnight' || raw === 'light' || raw === 'claude') {
    return raw;
  }
  return 'claude';
}

export function applyThemeToDocument(themeId: ThemeId): void {
  const meta = THEME_META[themeId] || THEME_META.claude;
  const root = document.documentElement;
  root.setAttribute('data-theme', meta.id);
  root.classList.toggle('dark', meta.colorScheme === 'dark');

  const metaScheme = document.querySelector<HTMLMetaElement>('meta[name="color-scheme"]');
  if (metaScheme) {
    metaScheme.content = meta.colorScheme;
  }

  if (window.circleDesktop?.setTitleBarTheme) {
    void window.circleDesktop
      .setTitleBarTheme({
        color: meta.titleBarColor,
        symbolColor: meta.titleBarSymbolColor,
      })
      .catch(() => {});
  }
}
