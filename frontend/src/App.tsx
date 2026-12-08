import { QueryClientProvider, type QueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { RouterProvider, type DataRouter } from 'react-router'

import { getToken, subscribe } from './auth/session'

export function App({ router, queryClient }: { router: DataRouter; queryClient: QueryClient }) {
  // Whenever the session ends (Sign out, or a 401), drop everything fetched for
  // it, so the next finisher to sign in never sees the previous one's data.
  useEffect(
    () =>
      subscribe(() => {
        if (getToken() === null) queryClient.clear()
      }),
    [queryClient],
  )

  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  )
}
