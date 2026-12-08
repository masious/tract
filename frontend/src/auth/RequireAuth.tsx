import type { ReactNode } from 'react'
import { Navigate } from 'react-router'

import { useToken } from './session'

/** Shows its children to a signed-in user and the login screen to anyone else.
 *  It re-renders when the token is cleared, which is how a 401 reaches login. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const token = useToken()
  if (token === null) return <Navigate to="/login" replace />
  return children
}
