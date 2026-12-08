// Shared by the component tests: render the real app against a stubbed API.
import { QueryClient } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { vi } from 'vitest'

import { App } from '../App'
import { routes } from '../routes'

type Handler = (request: Request) => Response | Promise<Response>

export function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

export const UNAUTHENTICATED = () => json(401, { detail: 'Not authenticated' })

/** Replaces `fetch`. Keys are "METHOD /path"; a call with no handler fails the
 *  request with a 500 that names it. Returns the mock, to inspect the requests. */
export function stubApi(handlers: Record<string, Handler>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const request = input instanceof Request ? input : new Request(input, init)
    const key = `${request.method} ${new URL(request.url).pathname}`
    const handler = handlers[key]
    return handler ? handler(request) : json(500, { detail: `No stub for ${key}` })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

/** Renders the whole app at `path`, as `main.tsx` does but in memory and without retries. */
export function renderApp(path = '/') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  return { router, queryClient, ...render(<App router={router} queryClient={queryClient} />) }
}

export const FIN_001 = { id: '11111111-1111-4111-8111-111111111111', code: 'FIN-001', name: 'Brightway Toys' }
export const FIN_004 = { id: '44444444-4444-4444-8444-444444444444', code: 'FIN-004', name: 'Maple & Finch' }

export function meOf(finisher: typeof FIN_001) {
  return {
    user: { id: '99999999-9999-4999-8999-999999999999', display_name: `${finisher.name} user` },
    finisher,
  }
}
