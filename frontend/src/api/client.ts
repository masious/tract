// The one way the app talks to the API.
//
// `api` is typed from the backend's OpenAPI document (`npm run gen:api`). It
// attaches the token to every call, and a 401 signs the user out: the token is
// cleared, and the route guard then shows the login screen.
import createClient, { type Middleware } from 'openapi-fetch'

import { clearToken, getToken } from '../auth/session'
import type { components, paths } from './schema'

export type Schemas = components['schemas']

/** A failed call. `status` is 0 when the server could not be reached at all. */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

const session: Middleware = {
  onRequest({ request }) {
    const token = getToken()
    if (token) request.headers.set('Authorization', `Bearer ${token}`)
    return request
  },
  onResponse({ response }) {
    if (response.status === 401) clearToken()
    return response
  },
}

export const api = createClient<paths>({
  // Paths in the OpenAPI document already start with /api/v1.
  baseUrl: window.location.origin,
  // Looked up per call, so tests can replace the global.
  fetch: (request) => globalThis.fetch(request),
})
api.use(session)

type Result<T> = { data?: T; error?: unknown; response: Response }

function detailOf(error: unknown, status: number): string {
  if (typeof error === 'object' && error !== null && 'detail' in error) {
    const { detail } = error
    if (typeof detail === 'string' && detail) return detail
  }
  return `The request failed (${status}).`
}

/** Returns the body of a successful call, or throws an `ApiError`. */
export async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  let result: Result<T>
  try {
    result = await call
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check your connection and try again.')
  }
  if (!result.response.ok) {
    throw new ApiError(result.response.status, detailOf(result.error, result.response.status))
  }
  return result.data as T
}

/** Text for an error shown to the user. */
export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong. Try again.'
}
