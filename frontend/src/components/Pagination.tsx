interface PaginationProps {
  /** Size of the whole filtered result, from the list envelope. */
  total: number
  limit: number
  offset: number
  onOffsetChange: (offset: number) => void
  /** What is being counted, plural: "toys". */
  noun?: string
}

const numbers = new Intl.NumberFormat('en-US')

/** Previous and Next for a limit/offset list, with "1–50 of 305 toys". */
export function Pagination({ total, limit, offset, onOffsetChange, noun = 'rows' }: PaginationProps) {
  if (total === 0) return null

  const first = Math.min(offset + 1, total)
  const last = Math.min(offset + limit, total)
  const hasPrevious = offset > 0
  const hasNext = offset + limit < total

  return (
    <nav className="pagination" aria-label="Pages">
      <p className="pagination__range" role="status">
        {numbers.format(first)}–{numbers.format(last)} of {numbers.format(total)} {noun}
      </p>
      <div className="pagination__buttons">
        <button
          type="button"
          className="button"
          disabled={!hasPrevious}
          onClick={() => onOffsetChange(Math.max(0, offset - limit))}
        >
          Previous
        </button>
        <button
          type="button"
          className="button"
          disabled={!hasNext}
          onClick={() => onOffsetChange(offset + limit)}
        >
          Next
        </button>
      </div>
    </nav>
  )
}
