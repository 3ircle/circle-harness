import { useId } from 'react';
import type { ProviderId } from '../types';

export const PROVIDER_META: Record<
  ProviderId,
  {
    name: string;
    shortName: string;
    host: string;
    subtitle: string;
  }
> = {
  qwen: {
    name: 'Qwen',
    shortName: 'QW',
    host: 'chat.qwen.ai',
    subtitle: 'مدل‌های Qwen3 / QwQ با پروفایل مجزا',
  },
  deepseek: {
    name: 'DeepSeek',
    shortName: 'DS',
    host: 'chat.deepseek.com',
    subtitle: 'مدل‌های DeepSeek Chat / Reasoner',
  },
};

type AvatarSize = 'xs' | 'sm' | 'md' | 'lg';

const SIZE_CLASS: Record<AvatarSize, string> = {
  xs: 'w-4 h-4 rounded-md',
  sm: 'w-6 h-6 rounded-lg',
  md: 'w-8 h-8 rounded-xl',
  lg: 'w-10 h-10 rounded-xl',
};

interface ProviderAvatarProps {
  provider: ProviderId;
  size?: AvatarSize;
  className?: string;
}

export function ProviderAvatar({ provider, size = 'md', className = '' }: ProviderAvatarProps) {
  const uid = useId();
  const gradId = `prov-grad-${provider}-${uid}`;

  if (provider === 'qwen') {
    return (
      <span
        className={`inline-flex items-center justify-center shrink-0 overflow-hidden shadow-sm ring-1 ring-violet-300/25 ${SIZE_CLASS[size]} ${className}`}
        aria-hidden="true"
      >
        <svg viewBox="0 0 40 40" fill="none" className="w-full h-full">
          <defs>
            <linearGradient id={gradId} x1="2" y1="2" x2="38" y2="38" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#7C5CFF" />
              <stop offset="55%" stopColor="#5B42F3" />
              <stop offset="100%" stopColor="#3B27B8" />
            </linearGradient>
          </defs>
          <rect width="40" height="40" fill={`url(#${gradId})`} />
          {/* Qwen geometric hexagonal star prism emblem */}
          <path
            d="M20 7.2L24.2 12.7L31.1 13.6L28.4 20L31.1 26.4L24.2 27.3L20 32.8L15.8 27.3L8.9 26.4L11.6 20L8.9 13.6L15.8 12.7L20 7.2Z"
            fill="white"
            fillOpacity="0.95"
          />
          <path
            d="M20 13.5L25.6 16.75V23.25L20 26.5L14.4 23.25V16.75L20 13.5Z"
            fill="#523BE0"
          />
          <path
            d="M20 16.5L23 18.25V21.75L20 23.5L17 21.75V18.25L20 16.5Z"
            fill="#E9E4FF"
          />
        </svg>
      </span>
    );
  }

  // DeepSeek stylized ocean-blue whale avatar
  return (
    <span
      className={`inline-flex items-center justify-center shrink-0 overflow-hidden shadow-sm ring-1 ring-sky-300/25 ${SIZE_CLASS[size]} ${className}`}
      aria-hidden="true"
    >
      <svg viewBox="0 0 40 40" fill="none" className="w-full h-full">
        <defs>
          <linearGradient id={gradId} x1="2" y1="2" x2="38" y2="38" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#5B8BFF" />
            <stop offset="55%" stopColor="#3B66F5" />
            <stop offset="100%" stopColor="#2442C5" />
          </linearGradient>
        </defs>
        <rect width="40" height="40" fill={`url(#${gradId})`} />
        {/* Stylized DeepSeek whale silhouette */}
        <path
          d="M31.8 19.6C31.1 14.3 26.7 10.6 21.1 10.8C16.7 11 13.8 13.8 12.1 16.9C11.1 16.5 9.8 15.1 9.5 13.3C8.2 14.3 7.6 16.1 8.1 17.8C7.1 18.1 6.2 18.8 5.8 19.7C7.2 20.4 8.9 20.5 10.3 20C11.1 24.9 15.3 29.1 21.3 29.2C27.5 29.3 32.4 25.1 31.8 19.6Z"
          fill="white"
          fillOpacity="0.96"
        />
        <path
          d="M20.3 24.8C22.4 25.4 24.7 25.1 26.5 23.9C24.9 26.2 22.1 27.3 19.4 26.7C17.4 26.2 15.9 24.8 15.2 23.1C16.7 24.1 18.4 24.3 20.3 24.8Z"
          fill="#2D52DC"
          fillOpacity="0.7"
        />
        <circle cx="24.8" cy="18.2" r="1.5" fill="#2442C5" />
      </svg>
    </span>
  );
}
