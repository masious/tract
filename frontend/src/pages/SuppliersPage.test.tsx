// The Suppliers table, through the real app and a stubbed API.
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { setToken } from '../auth/session'
import { FIN_001, json, meOf, renderApp, stubApi } from '../test/helpers'
import { flag, supplierItem } from '../test/suppliers'

const ORIENT = supplierItem(1, {
  name: 'Orient Components',
  factory_count: 5,
  part_count: 10,
  toy_count: 27,
})

/** Signs in and answers `/suppliers` from a 120-supplier catalog, honoring
 *  `limit` and `offset`. Returns the query string of every request, in order. */
function stubSuppliers(total = 120, first: ReturnType<typeof supplierItem> = ORIENT) {
  const requests: URLSearchParams[] = []
  setToken('token-001')
  stubApi({
    'GET /api/v1/me': () => json(200, meOf(FIN_001)),
    'GET /api/v1/suppliers': (request) => {
      const query = new URL(request.url).searchParams
      requests.push(query)
      const limit = Number(query.get('limit') ?? 50)
      const offset = Number(query.get('offset') ?? 0)
      const count = Math.max(0, Math.min(limit, total - offset))
      const items = Array.from({ length: count }, (_, i) => (offset + i === 0 ? first : supplierItem(offset + i + 1)))
      return json(200, { items, total, limit, offset })
    },
    [`GET /api/v1/suppliers/${ORIENT.id}`]: () => json(200, { ...ORIENT, factories: [] }),
  })
  return requests
}

const lastOf = (requests: URLSearchParams[]) => Object.fromEntries(requests[requests.length - 1] ?? [])
const cellsOf = (row: HTMLElement) =>
  within(row)
    .getAllByRole('cell')
    .map((cell) => cell.textContent)

describe('Suppliers', () => {
  it('lists suppliers with country, counts and a status that has text', async () => {
    const requests = stubSuppliers(2)
    renderApp('/suppliers')

    const row = (await screen.findByRole('link', { name: 'SUP-001' })).closest('tr')!
    expect(cellsOf(row)).toEqual(['SUP-001', 'Orient Components', 'Poland', '5', '10', '27', 'Clear'])

    expect(screen.getByRole('status')).toHaveTextContent('1–2 of 2 suppliers')
    expect(lastOf(requests)).toEqual({ limit: '50', offset: '0' })
  })

  it('tells a flagged supplier from one with only flagged factories', async () => {
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      'GET /api/v1/suppliers': () =>
        json(200, {
          items: [
            supplierItem(1, { active_flag: flag(1, 'Audit failed') }),
            supplierItem(2, { active_flag: flag(2, 'Audit failed'), flagged_factory_count: 2 }),
            supplierItem(3, { flagged_factory_count: 1 }),
            supplierItem(4),
          ],
          total: 4,
          limit: 50,
          offset: 0,
        }),
    })
    renderApp('/suppliers')

    await screen.findByRole('link', { name: 'SUP-001' })
    const status = (code: string) => cellsOf(screen.getByRole('link', { name: code }).closest('tr')!).at(-1)
    expect(status('SUP-001')).toBe('Flagged')
    expect(status('SUP-002')).toBe('Flagged2 flagged factories')
    expect(status('SUP-003')).toBe('1 flagged factory')
    expect(status('SUP-004')).toBe('Clear')
  })

  it('reads search, filter and page from the address, as after a reload', async () => {
    const requests = stubSuppliers()
    renderApp('/suppliers?q=sup&flagged=true&offset=50')

    expect(await screen.findByRole('link', { name: 'SUP-051' })).toBeInTheDocument()
    expect(lastOf(requests)).toEqual({ q: 'sup', flagged: 'true', limit: '50', offset: '50' })
    expect(requests).toHaveLength(1)

    expect(screen.getByRole('searchbox', { name: 'Search suppliers' })).toHaveValue('sup')
    expect(screen.getByRole('combobox', { name: 'Status' })).toHaveValue('true')
    expect(screen.getByRole('status')).toHaveTextContent('51–100 of 120 suppliers')
  })

  it('puts the filter and the page in the address and follows the back button', async () => {
    const user = userEvent.setup()
    const requests = stubSuppliers()
    const { router } = renderApp('/suppliers')
    await screen.findByRole('link', { name: 'SUP-001' })

    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByRole('link', { name: 'SUP-051' })).toBeInTheDocument()
    expect(router.state.location.search).toBe('?offset=50')

    await user.selectOptions(screen.getByRole('combobox', { name: 'Status' }), 'Flagged')
    await waitFor(() => expect(lastOf(requests)).toEqual({ flagged: 'true', limit: '50', offset: '0' }))
    expect(router.state.location.search).toBe('?flagged=true')

    await act(() => router.navigate(-1))
    expect(router.state.location.search).toBe('?offset=50')
    expect(await screen.findByRole('link', { name: 'SUP-051' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Status' })).toHaveValue('')
  })

  it('puts the search in the address and returns to the first page', async () => {
    const user = userEvent.setup()
    const requests = stubSuppliers()
    const { router } = renderApp('/suppliers?flagged=false&offset=50')
    await screen.findByRole('link', { name: 'SUP-051' })

    await user.type(screen.getByRole('searchbox', { name: 'Search suppliers' }), 'orient')
    await waitFor(() => expect(router.state.location.search).toBe('?flagged=false&q=orient'))
    await waitFor(() => expect(lastOf(requests)).toEqual({ q: 'orient', flagged: 'false', limit: '50', offset: '0' }))
  })

  it('keeps search, filter and page when a supplier is opened and the user goes back', async () => {
    const user = userEvent.setup()
    stubSuppliers()
    const { router } = renderApp('/suppliers?q=sup&flagged=false')
    await user.click(await screen.findByRole('link', { name: 'SUP-001' }))

    expect(await screen.findByRole('heading', { name: 'Orient Components' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe(`/suppliers/${ORIENT.id}`)
    expect(screen.getByRole('link', { name: '← All suppliers' })).toHaveAttribute(
      'href',
      '/suppliers?q=sup&flagged=false',
    )

    await act(() => router.navigate(-1))
    expect(await screen.findByRole('link', { name: 'SUP-001' })).toBeInTheDocument()
    expect(router.state.location.search).toBe('?q=sup&flagged=false')
  })

  it('says so when nothing matches', async () => {
    stubSuppliers(0)
    renderApp('/suppliers?flagged=true')

    expect(await screen.findByText('No suppliers match this search and filter.')).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Pages' })).not.toBeInTheDocument()
  })

  it('shows the error and retries', async () => {
    const user = userEvent.setup()
    let calls = 0
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      'GET /api/v1/suppliers': () =>
        ++calls === 1
          ? json(500, { detail: 'Internal server error' })
          : json(200, { items: [ORIENT], total: 1, limit: 50, offset: 0 }),
    })
    renderApp('/suppliers')

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load suppliers. Internal server error')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: 'SUP-001' })).toBeInTheDocument()
  })
})
