import type { ReactNode } from 'react'

export type StatusTone = 'danger' | 'ok' | 'warning' | 'neutral'

// One shape per tone, so the status reads without color: the text says it, the
// icon repeats it, and color only reinforces both.
const ICONS: Record<StatusTone, ReactNode> = {
  // flag
  danger: <path d="M4 14V2m0 1h7.5l-1.8 2.75L11.5 8.5H4" />,
  // check
  ok: <path d="m3 8.5 3.2 3.2L13 4.8" />,
  // triangle with a mark
  warning: <path d="M8 2.2 14.2 13H1.8zM8 6.4v3.2M8 11.3v.2" />,
  // dash
  neutral: <path d="M4 8h8" />,
}

/** A status with its text and a matching icon. `children` is the text and is required:
 *  a badge never relies on color alone. */
export function StatusBadge({ tone, children }: { tone: StatusTone; children: ReactNode }) {
  return (
    <span className={`badge badge--${tone}`} data-tone={tone}>
      <svg
        className="badge__icon"
        viewBox="0 0 16 16"
        width="14"
        height="14"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
        focusable="false"
      >
        {ICONS[tone]}
      </svg>
      <span>{children}</span>
    </span>
  )
}
