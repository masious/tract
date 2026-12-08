/** The FairToy mark: three toy blocks joined by one line, the way the product
 *  joins a toy to its parts and suppliers. Decorative; the name is in text. */
export function BrandMark({ size = 28 }: { size?: number }) {
  return (
    <svg
      className="brand-mark"
      width={(size * 44) / 20}
      height={size}
      viewBox="0 0 44 20"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M8 10h28" stroke="currentColor" strokeWidth="2" opacity="0.45" />
      <rect x="1" y="3" width="14" height="14" rx="2.5" fill="var(--block-blue)" />
      <circle cx="22" cy="10" r="6" fill="var(--block-red)" />
      <path d="M36.5 3.5 43 16H30z" fill="var(--block-yellow)" strokeLinejoin="round" />
    </svg>
  )
}

const CHAIN = [
  { label: 'Toy', note: 'what you sell' },
  { label: 'Part', note: 'what goes into it' },
  { label: 'Factory', note: 'where the part is made' },
  { label: 'Supplier', note: 'who runs the factory' },
] as const

/** The trace the product follows, drawn as four linked blocks. */
export function TraceChain() {
  return (
    <ol className="trace-chain">
      {CHAIN.map((link, index) => (
        <li key={link.label} className={`trace-chain__link trace-chain__link--${index + 1}`}>
          <span className="trace-chain__block" aria-hidden="true" />
          <span className="trace-chain__label">{link.label}</span>
          <span className="trace-chain__note">{link.note}</span>
        </li>
      ))}
    </ol>
  )
}
