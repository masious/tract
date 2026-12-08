// The Toys table, through the real app and a stubbed API.
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { setToken } from '../auth/session'
import { FIN_001, json, meOf, renderApp, stubApi } from '../test/helpers'

const TOY_ID = 'aaaaaaaa-0000-4000-8000-000000000092'

function toy(n: number, overrides: Record<string, unknown> = {}) {
  const code = `TOY-${String(n).padStart(4, '0')}`
  return {
    id: `aaaaaaaa-0000-4000-8000-${String(n).padStart(12, '0')}`,
    code,
    name: `Toy ${n}`,
    retail_price_usd: '9.99',
    units_per_year: 1000,
    annual_revenue_usd: '9990.00',
    part_count: 20,
    affected: false,
    flagged_part_count: 0,
    ...overrides,
  }
}

const COMET = toy(92, {
  name: 'Comet Fort',
  retail_price_usd: '12.27',
  units_per_year: 860078,
  annual_revenue_usd: '10553157.06',
  part_count: 47,
  affected: true,
  flagged_part_count: 2,
})

/** Signs in and answers `/toys` from a 120-toy catalog, honoring `limit` and
 *  `offset`. Returns the query string of every `/toys` request, in order. */
function stubToys(total = 120) {
  const requests: URLSearchParams[] = []
  setToken('token-001')
  stubApi({
    'GET /api/v1/me': () => json(200, meOf(FIN_001)),
    'GET /api/v1/toys': (request) => {
      const query = new URL(request.url).searchParams
      requests.push(query)
      const limit = Number(query.get('limit') ?? 50)
      const offset = Number(query.get('offset') ?? 0)
      const count = Math.max(0, Math.min(limit, total - offset))
      const items = Array.from({ length: count }, (_, i) => (offset + i === 0 ? COMET : toy(offset + i + 1)))
      return json(200, { items, total, limit, offset })
    },
    [`GET /api/v1/toys/${TOY_ID}`]: () => json(200, { ...COMET, bom: [] }),
  })
  return requests
}

const lastOf = (requests: URLSearchParams[]) => Object.fromEntries(requests[requests.length - 1] ?? [])

describe('Toys', () => {
  it('lists toys with price, volume, parts and a status that has text', async () => {
    const requests = stubToys(2)
    renderApp('/toys')

    const affected = (await screen.findByRole('link', { name: 'TOY-0092' })).closest('tr')!
    expect(within(affected).getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
      'TOY-0092',
      'Comet Fort',
      '$12.27',
      '860,078',
      '47',
      'Affected2 flagged parts',
    ])

    const clear = screen.getByRole('link', { name: 'TOY-0002' }).closest('tr')!
    expect(within(clear).getByText('Clear')).toBeInTheDocument()

    expect(screen.getByRole('status')).toHaveTextContent('1–2 of 2 toys')
    expect(lastOf(requests)).toEqual({ limit: '50', offset: '0' })
  })

  it('reads search, filter and page from the address, as after a reload', async () => {
    const requests = stubToys()
    renderApp('/toys?q=toy&affected=true&offset=50')

    expect(await screen.findByRole('link', { name: 'TOY-0051' })).toBeInTheDocument()
    expect(lastOf(requests)).toEqual({ q: 'toy', affected: 'true', limit: '50', offset: '50' })
    expect(requests).toHaveLength(1)

    expect(screen.getByRole('searchbox', { name: 'Search toys' })).toHaveValue('toy')
    expect(screen.getByRole('combobox', { name: 'Status' })).toHaveValue('true')
    expect(screen.getByRole('status')).toHaveTextContent('51–100 of 120 toys')
  })

  it('ignores values in the address that make no sense', async () => {
    const requests = stubToys()
    renderApp('/toys?affected=maybe&offset=-7')

    expect(await screen.findByRole('link', { name: 'TOY-0092' })).toBeInTheDocument()
    expect(lastOf(requests)).toEqual({ limit: '50', offset: '0' })
  })

  it('puts the page in the address and follows the back button', async () => {
    const user = userEvent.setup()
    const requests = stubToys()
    const { router } = renderApp('/toys')
    await screen.findByRole('link', { name: 'TOY-0092' })

    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByRole('link', { name: 'TOY-0051' })).toBeInTheDocument()
    expect(router.state.location.search).toBe('?offset=50')

    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByRole('link', { name: 'TOY-0101' })).toBeInTheDocument()
    expect(router.state.location.search).toBe('?offset=100')
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()

    await act(() => router.navigate(-1))
    expect(await screen.findByRole('link', { name: 'TOY-0051' })).toBeInTheDocument()
    expect(router.state.location.search).toBe('?offset=50')

    await act(() => router.navigate(-1))
    expect(await screen.findByRole('link', { name: 'TOY-0092' })).toBeInTheDocument()
    expect(router.state.location.search).toBe('')
    expect(requests.slice(0, 3).map((query) => query.get('offset'))).toEqual(['0', '50', '100'])
  })

  it('puts the filter in the address, returns to the first page, and undoes it on back', async () => {
    const user = userEvent.setup()
    const requests = stubToys()
    const { router } = renderApp('/toys?offset=50')
    await screen.findByRole('link', { name: 'TOY-0051' })

    await user.selectOptions(screen.getByRole('combobox', { name: 'Status' }), 'Affected')
    await waitFor(() => expect(lastOf(requests)).toEqual({ affected: 'true', limit: '50', offset: '0' }))
    expect(router.state.location.search).toBe('?affected=true')

    await user.selectOptions(screen.getByRole('combobox', { name: 'Status' }), 'Not affected')
    await waitFor(() => expect(lastOf(requests)).toEqual({ affected: 'false', limit: '50', offset: '0' }))

    await act(() => router.navigate(-1))
    expect(router.state.location.search).toBe('?affected=true')
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Status' })).toHaveValue('true'))

    await act(() => router.navigate(-1))
    expect(router.state.location.search).toBe('?offset=50')
    expect(screen.getByRole('combobox', { name: 'Status' })).toHaveValue('')
  })

  it('puts the search in the address and returns to the first page', async () => {
    const user = userEvent.setup()
    const requests = stubToys()
    const { router } = renderApp('/toys?affected=false&offset=50')
    await screen.findByRole('link', { name: 'TOY-0051' })

    await user.type(screen.getByRole('searchbox', { name: 'Search toys' }), 'comet')
    await waitFor(() => expect(router.state.location.search).toBe('?affected=false&q=comet'))
    await waitFor(() => expect(lastOf(requests)).toEqual({ q: 'comet', affected: 'false', limit: '50', offset: '0' }))

    await user.click(screen.getByRole('button', { name: 'Clear' }))
    await waitFor(() => expect(router.state.location.search).toBe('?affected=false'))
  })

  it('keeps search, filter and page when a toy is opened and the user goes back', async () => {
    const user = userEvent.setup()
    stubToys()
    const { router } = renderApp('/toys?q=toy&affected=true')
    await user.click(await screen.findByRole('link', { name: 'TOY-0092' }))

    expect(await screen.findByRole('heading', { name: 'Comet Fort' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe(`/toys/${TOY_ID}`)
    // The link on the detail screen leads to the same list.
    expect(screen.getByRole('link', { name: '← All toys' })).toHaveAttribute('href', '/toys?q=toy&affected=true')

    await act(() => router.navigate(-1))
    expect(await screen.findByRole('link', { name: 'TOY-0092' })).toBeInTheDocument()
    expect(router.state.location.search).toBe('?q=toy&affected=true')
    expect(screen.getByRole('searchbox', { name: 'Search toys' })).toHaveValue('toy')
    expect(screen.getByRole('combobox', { name: 'Status' })).toHaveValue('true')
  })

  it('says so when nothing matches', async () => {
    stubToys(0)
    renderApp('/toys?q=zzz')

    expect(await screen.findByText('No toys match this search and filter.')).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Pages' })).not.toBeInTheDocument()
  })

  it('shows the error and retries', async () => {
    const user = userEvent.setup()
    let calls = 0
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      'GET /api/v1/toys': () =>
        ++calls === 1 ? json(500, { detail: 'Internal server error' }) : json(200, { items: [COMET], total: 1, limit: 50, offset: 0 }),
    })
    renderApp('/toys')

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load toys. Internal server error')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: 'TOY-0092' })).toBeInTheDocument()
  })
})
