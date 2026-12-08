// Query definitions shared by more than one screen.
import { queryOptions, type QueryClient } from '@tanstack/react-query'

import { api, unwrap } from './client'

export const meQuery = queryOptions({
  queryKey: ['me'],
  queryFn: () => unwrap(api.GET('/api/v1/me')),
  staleTime: Infinity,
})

export const finishersQuery = queryOptions({
  queryKey: ['auth', 'finishers'],
  queryFn: () => unwrap(api.GET('/api/v1/auth/finishers')),
})

/** One supplier with its factories. Supplier detail and the factory filter on Affected toys share it. */
export function supplierDetailQuery(supplierId: string) {
  return queryOptions({
    queryKey: ['suppliers', 'detail', supplierId],
    queryFn: () =>
      unwrap(api.GET('/api/v1/suppliers/{supplier_id}', { params: { path: { supplier_id: supplierId } } })),
  })
}

/** The first element of every query key whose result changes when a flag is
 *  raised or cleared. A new screen that shows flag-dependent data adds its key here. */
export const FLAG_DEPENDENT_KEYS = [['toys'], ['suppliers'], ['affected-toys'], ['flags'], ['summary']] as const

/** Marks everything a flag or unflag can change as stale and refetches what is
 *  on screen. Resolves when those refetches have finished, whether or not they succeeded. */
export function invalidateFlagDependent(queryClient: QueryClient): Promise<unknown> {
  return Promise.all(FLAG_DEPENDENT_KEYS.map((queryKey) => queryClient.invalidateQueries({ queryKey })))
}
