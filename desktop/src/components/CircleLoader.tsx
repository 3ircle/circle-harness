import type { CSSProperties } from 'react';
import type { ProviderId } from '../types';

type LoaderSize = 'xs' | 'sm' | 'md' | 'lg';

const SIZE_CONFIG: Record<LoaderSize, { size: string; thickness: string }> = {
  xs: { size: '14px', thickness: '2px' },
  sm: { size: '18px', thickness: '2px' },
  md: { size: '24px', thickness: '2.5px' },
  lg: { size: '32px', thickness: '3px' },
};

interface CircleLoaderProps {
  size?: LoaderSize;
  provider?: ProviderId;
  satellite?: boolean;
  label?: string;
  className?: string;
}

export function CircleLoader({
  size = 'sm',
  provider,
  satellite = false,
  label = 'در حال بارگذاری',
  className = '',
}: CircleLoaderProps) {
  const cfg = SIZE_CONFIG[size];
  const style = {
    '--loader-size': cfg.size,
    '--loader-thickness': cfg.thickness,
  } as CSSProperties;

  return (
    <span
      className={`circle-loader-wrap ${className}`}
      data-provider={provider}
      style={style}
    >
      <progress aria-label={label} className="circle-progress-ring" />
      <span className="circle-loader-core" aria-hidden="true" />
      {satellite && <span className="circle-loader-satellite" aria-hidden="true" />}
    </span>
  );
}

interface CircleChatLoaderProps {
  text: string;
  provider?: ProviderId;
}

export function CircleChatLoader({ text, provider }: CircleChatLoaderProps) {
  const accentStyle = (
    provider === 'qwen'
      ? { '--loader-accent': '#8b6eff' }
      : provider === 'zai'
      ? { '--loader-accent': '#38bdf8' }
      : provider === 'chatgpt'
      ? { '--loader-accent': '#10a37f' }
      : provider === 'deepseek'
      ? { '--loader-accent': '#5b8bff' }
      : { '--loader-accent': 'var(--accent)' }
  ) as CSSProperties;

  return (
    <div
      dir="rtl"
      role="status"
      aria-live="polite"
      style={accentStyle}
      className="inline-flex items-center gap-3 px-3.5 py-2 rounded-2xl border border-tint/[0.08] bg-sidebar/90 shadow-sm"
    >
      <CircleLoader size="md" provider={provider} satellite label={text} />
      <span className="circle-shimmer-text text-xs font-medium leading-relaxed">
        {text}
      </span>
      <span className="inline-flex items-center gap-1 pt-0.5" aria-hidden="true">
        <span className="circle-wave-dot" style={{ '--dot-i': 0 } as CSSProperties} />
        <span className="circle-wave-dot" style={{ '--dot-i': 1 } as CSSProperties} />
        <span className="circle-wave-dot" style={{ '--dot-i': 2 } as CSSProperties} />
      </span>
    </div>
  );
}
