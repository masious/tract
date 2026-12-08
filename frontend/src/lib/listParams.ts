// The state of a list screen (search, yes/no filter, page) kept in the URL, so
// it survives a reload, can be shared as a link, and follows the back button.
import { useCallback, useMemo } from 'react'
import { useSearchParams } from 'react-router'

/** Rows per page on every list screen. */
export const PAGE_SIZE = 50

export interface ListParams {
  /** The applied search; '' when there is none. */
  q: string
  /** Rows skipped; always a whole number of pages from 0. */
  offset: number
  /** The yes/no filter; `undefined` shows everything. */
  filter: boolean | undefined
  setQ: (q: string) => void
  setOffset: (offset: number) => void
  setFilter: (filter: boolean | undefined) => void
}

function parseOffset(raw: string | null): number {
  if (raw === null || !/^\d+$/.test(raw)) return 0
  const value = Number(raw)
  return Number.isSafeInteger(value) ? value - (value % PAGE_SIZE) : 0
}

function parseFilter(raw: string | null): boolean | undefined {
  return raw === 'true' ? true : raw === 'false' ? false : undefined
}

/** Reads `q`, `offset` and the yes/no filter named `filterKey` from the query
 *  string. A screen with no yes/no filter leaves `filterKey` out. A value that makes no sense is read as absent. Changing the search
 *  or the filter returns to the first page. A new page or filter adds a
 *  history entry; search text replaces the current one, so the back button
 *  does not step through half-typed words. */
export function useListParams(filterKey?: string): ListParams {
  const [params, setParams] = useSearchParams()

  const change = useCallback(
    (edit: (next: URLSearchParams) => void, replace: boolean) => {
      setParams(
        (current) => {
          const next = new URLSearchParams(current)
          edit(next)
          return next
        },
        { replace },
      )
    },
    [setParams],
  )

  const setQ = useCallback(
    (q: string) =>
      change((next) => {
        if (q) next.set('q', q)
        else next.delete('q')
        next.delete('offset')
      }, true),
    [change],
  )

  const setOffset = useCallback(
    (offset: number) =>
      change((next) => {
        if (offset > 0) next.set('offset', String(offset))
        else next.delete('offset')
      }, false),
    [change],
  )

  const setFilter = useCallback(
    (filter: boolean | undefined) =>
      change((next) => {
        if (!filterKey) return
        if (filter === undefined) next.delete(filterKey)
        else next.set(filterKey, String(filter))
        next.delete('offset')
      }, false),
    [change, filterKey],
  )

  return {
    q: (params.get('q') ?? '').trim().slice(0, 100),
    offset: parseOffset(params.get('offset')),
    filter: filterKey ? parseFilter(params.get(filterKey)) : undefined,
    setQ,
    setOffset,
    setFilter,
  }
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** Reads id filters such as `supplier_id` from the query string, beside
 *  `useListParams`. A value that is not a UUID is read as absent, because the
 *  API would reject it. `set` changes any of them in one step (`undefined`
 *  removes one), returns to the first page and adds a history entry. */
export function useIdParams<Key extends string>(
  keys: readonly Key[],
): { ids: Record<Key, string | undefined>; setIds: (changes: Partial<Record<Key, string | undefined>>) => void } {
  const [params, setParams] = useSearchParams()
  const joined = keys.join(',')

  const ids = useMemo(() => {
    const result = {} as Record<Key, string | undefined>
    for (const key of joined.split(',') as Key[]) {
      const raw = params.get(key)
      result[key] = raw !== null && UUID.test(raw) ? raw : undefined
    }
    return result
  }, [params, joined])

  const setIds = useCallback(
    (changes: Partial<Record<Key, string | undefined>>) =>
      setParams((current) => {
        const next = new URLSearchParams(current)
        for (const [key, value] of Object.entries(changes) as [Key, string | undefined][]) {
          if (value) next.set(key, value)
          else next.delete(key)
        }
        next.delete('offset')
        return next
      }),
    [setParams],
  )

  return { ids, setIds }
}
