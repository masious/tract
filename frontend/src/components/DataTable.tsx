import { Fragment, type ReactNode } from 'react'

import { errorMessage } from '../api/client'

export interface Column<Row> {
  /** Unique within the table. */
  key: string
  header: string
  cell: (row: Row) => ReactNode
  /** Numbers and money align right. */
  align?: 'left' | 'right'
}

interface DataTableProps<Row> {
  /** Names the table for assistive technology; not shown. */
  caption: string
  columns: Column<Row>[]
  /** `undefined` until the first response arrives. */
  rows: Row[] | undefined
  rowKey: (row: Row) => string
  /** Extra class for a row's `<tr>`, for example to highlight it. */
  rowClassName?: (row: Row) => string | undefined
  /** Content drawn in a full-width row under a row, for a row that expands. Return `null` to draw none. */
  expandedRow?: (row: Row) => ReactNode
  isLoading: boolean
  /** Any thrown value; an `ApiError` shows its own message. */
  error?: unknown
  onRetry?: () => void
  /** Shown when the request succeeded with no rows. */
  emptyMessage?: string
  /** Rows to sketch while loading. */
  skeletonRows?: number
}

/** A table that always shows exactly one of: loading, error, empty, rows.
 *  The header stays in place in every state so the page does not jump. */
export function DataTable<Row>({
  caption,
  columns,
  rows,
  rowKey,
  rowClassName,
  expandedRow,
  isLoading,
  error,
  onRetry,
  emptyMessage = 'Nothing to show.',
  skeletonRows = 6,
}: DataTableProps<Row>) {
  const state = error ? 'error' : isLoading || rows === undefined ? 'loading' : rows.length === 0 ? 'empty' : 'rows'

  return (
    <div className="table-wrap">
      <table className="table" data-state={state} aria-busy={state === 'loading'}>
        <caption className="visually-hidden">{caption}</caption>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} scope="col" className={column.align === 'right' ? 'is-right' : undefined}>
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {state === 'loading' ? (
            <>
              <tr className="table__message-row">
                <td colSpan={columns.length}>
                  <span className="visually-hidden" role="status">
                    Loading {caption.toLowerCase()}…
                  </span>
                </td>
              </tr>
              {Array.from({ length: skeletonRows }, (_, index) => (
                <tr key={index} className="table__skeleton-row" aria-hidden="true">
                  {columns.map((column) => (
                    <td key={column.key}>
                      <span className="skeleton" />
                    </td>
                  ))}
                </tr>
              ))}
            </>
          ) : null}

          {state === 'error' ? (
            <tr className="table__message-row">
              <td colSpan={columns.length}>
                <div className="table__message" role="alert">
                  <p>
                    <strong>Could not load {caption.toLowerCase()}.</strong> {errorMessage(error)}
                  </p>
                  {onRetry ? (
                    <button type="button" className="button" onClick={onRetry}>
                      Try again
                    </button>
                  ) : null}
                </div>
              </td>
            </tr>
          ) : null}

          {state === 'empty' ? (
            <tr className="table__message-row">
              <td colSpan={columns.length}>
                <div className="table__message">
                  <p>{emptyMessage}</p>
                </div>
              </td>
            </tr>
          ) : null}

          {state === 'rows'
            ? rows!.map((row) => {
                const detail = expandedRow?.(row)
                return (
                  <Fragment key={rowKey(row)}>
                    <tr className={rowClassName?.(row)}>
                      {columns.map((column) => (
                        <td key={column.key} className={column.align === 'right' ? 'is-right' : undefined}>
                          {column.cell(row)}
                        </td>
                      ))}
                    </tr>
                    {detail != null && detail !== false ? (
                      <tr className="table__detail-row">
                        <td colSpan={columns.length}>{detail}</td>
                      </tr>
                    ) : null}
                  </Fragment>
                )
              })
            : null}
        </tbody>
      </table>
    </div>
  )
}
