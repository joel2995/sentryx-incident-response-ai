/* ResolveX brand marks as inline SVG (crisp at any size, theme-aware, no image files). */
import { useId } from "react";

/** ResolveX logo: a hexagon (a system) closed by a check stroke that also reads as the "X" of ResolveX. */
export function LogoMark({ size = 32, className = "" }: { size?: number; className?: string }) {
  const g = useId();
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" className={className} aria-hidden="true">
      <defs>
        <linearGradient id={g} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="var(--brand-from)" />
          <stop offset="1" stopColor="var(--brand-to)" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill={`url(#${g})`} />
      <path d="M16 5.8 24.8 10.9v10.2L16 26.2 7.2 21.1V10.9Z" fill="none" stroke="white" strokeOpacity=".45" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="m11.2 16.4 3.4 3.4 6.4-7.6" fill="none" stroke="white" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** Rex: a friendly troubleshooting companion - rounded visor, two "scan" eyes and a signal antenna. */
export function RexAvatar({ size = 28, className = "" }: { size?: number; className?: string }) {
  const g = useId();
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" className={className} aria-hidden="true">
      <defs>
        <linearGradient id={g} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="var(--brand-from)" />
          <stop offset="1" stopColor="var(--brand-to)" />
        </linearGradient>
      </defs>
      <circle cx="20" cy="20" r="20" fill={`url(#${g})`} />
      <path d="M20 7.5v3.2" stroke="white" strokeWidth="2" strokeLinecap="round" />
      <circle cx="20" cy="6.6" r="1.9" fill="white" />
      <rect x="9.5" y="12" width="21" height="16.5" rx="7" fill="white" />
      <rect x="12.4" y="15.3" width="15.2" height="8.4" rx="4.2" fill="#1e1b4b" />
      <circle cx="16.6" cy="19.5" r="1.9" fill="#67e8f9" />
      <circle cx="23.4" cy="19.5" r="1.9" fill="#67e8f9" />
      <path d="M16.5 31.2h7" stroke="white" strokeOpacity=".7" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}
