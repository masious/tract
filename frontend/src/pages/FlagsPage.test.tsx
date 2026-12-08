// Flag history, through the real app and a stubbed API.
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { setToken } from '../auth/session'
import { factoryRef } from '../test/affected'
import { FIN_001, json, meOf, renderApp, stubApi } from '../test/helpers'
import { SUPPLIER_ID, flag } from '../test/suppliers'

const ACTIVE = flag(2, 'Locked fire exits', factoryRef(64))
const CLEARED = {
  ...flag(1, 'Audit found under-age workers'),
  flagged_at: '2026-11-02T08:00:00Z',
  cleared_reason: 'Re-audit passed',
  cleared_by: { id: '88888888-8888-4888-8888-888888888888', display_name: 'Second user' },
  cleared_at: '2026-11-20T16:45:00Z',
  active: false,
}

function stubFlags(items: unknown[], path = '/flags') {
  const requests: URLSearchParams[] = []
  setToken('token-001')
  stubApi({
    'GET /api/v1/me': () => json(200, meOf(FIN_001)),
    'GET /api/v1/flags': (request) => {
      requests.push(new URL(request.url).searchParams)
      return json(200, { items, total: items.length, limit: 50, offset: 0 })
    },
  })
  return { requests, ...renderApp(path) }
}

const lastOf = (requests: URLSearchParams[]) => Object.fromEntries(requests[requests.length - 1] ?? [])

describe('Flag history', () => {
  it('lists active and cleared flags with who, when and why', async () => {
    const { requests } = stubFlags([ACTIVE, CLEARED])

    const table = await screen.findByRole('table', { name: 'Flags' })
    await within(table).findByText('FAC-0064')
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows.map((row) => within(row).getAllByRole('cell').map((cell) => cell.textContent))).toEqual([
      [
        'FactoryFAC-0064FAC-0064 plantof SUP-014 Harbor Plastics',
        'Active',
        'Dec 8, 2026 by Brightway Toys userLocked fire exits',
        'Not cleared',
      ],
      [
        'SupplierSUP-014Harbor Plastics',
        'Cleared',
        'Nov 2, 2026 by Brightway Toys userAudit found under-age workers',
        'Nov 20, 2026 by Second userRe-audit passed',
      ],
    ])
    expect(within(rows[1]!).getByRole('link', { name: 'SUP-014' })).toHaveAttribute(
      'href',
      `/suppliers/${SUPPLIER_ID}`,
    )
    expect(screen.getByRole('status')).toHaveTextContent('1–2 of 2 flags')
    expect(lastOf(requests)).toEqual({ limit: '50', offset: '0' })
  })

  it('reads the status filter from the address and writes it back', async () => {
    const user = userEvent.setup()
    const { requests, router } = stubFlags([ACTIVE], '/flags?active=true&q=fac')

    await screen.findByText('FAC-0064')
    expect(lastOf(requests)).toEqual({ q: 'fac', active: 'true', limit: '50', offset: '0' })
    expect(screen.getByRole('combobox', { name: 'Status' })).toHaveValue('true')
    expect(screen.getByRole('searchbox', { name: 'Search flags' })).toHaveValue('fac')

    await user.selectOptions(screen.getByRole('combobox', { name: 'Status' }), 'Cleared')
    expect(router.state.location.search).toBe('?active=false&q=fac')
  })

  it('says that nothing has been flagged yet when there are no flags', async () => {
    stubFlags([])

    expect(await screen.findByText('No supplier or factory has been flagged yet.')).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Pages' })).not.toBeInTheDocument()
  })

  it('says that nothing matches when a filter leaves no flag', async () => {
    stubFlags([], '/flags?active=false')

    expect(await screen.findByText('No flags match this search and filter.')).toBeInTheDocument()
  })

  it('shows the error state', async () => {
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      'GET /api/v1/flags': () => json(500, { detail: 'Internal server error' }),
    })
    renderApp('/flags')

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load flags. Internal server error')
  })
})
