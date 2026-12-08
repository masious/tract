// The dashboard home, through the real app and a stubbed API.
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { setToken } from '../auth/session'
import { EMPTY_PAGE, NO_AFFECTED_TOYS, affectedPage, affectedToy, factoryRef, summary, tracePath } from '../test/affected'
import { FIN_001, json, meOf, renderApp, stubApi } from '../test/helpers'
import { flag } from '../test/suppliers'

interface Bodies {
  summary: unknown
  affected: unknown
  flags: unknown
}

function stubDashboard(bodies: Bodies) {
  const requests: Record<string, URLSearchParams> = {}
  const answer = (body: unknown) => (request: Request) => {
    const url = new URL(request.url)
    requests[url.pathname] = url.searchParams
    return json(200, body)
  }
  setToken('token-001')
  stubApi({
    'GET /api/v1/me': () => json(200, meOf(FIN_001)),
    'GET /api/v1/summary': answer(bodies.summary),
    'GET /api/v1/affected-toys': answer(bodies.affected),
    'GET /api/v1/flags': answer(bodies.flags),
  })
  return { requests, ...renderApp('/') }
}

const tile = (label: string) => within(screen.getByLabelText('Summary figures')).getByText(label).nextElementSibling

describe('Dashboard', () => {
  it('shows the tiles, the toys with the highest revenue at risk and the active flags', async () => {
    const toys = [
      affectedToy(92, { name: 'Comet Fort', units_per_year: 860078, annual_revenue_usd: '10553157.06' }),
      affectedToy(32, { name: 'Willow Pony', flagged_part_count: 2 }),
    ]
    const { requests } = stubDashboard({
      summary: summary({
        affected_toy_count: 27,
        flagged_supplier_count: 1,
        flagged_factory_count: 2,
        units_per_year_at_risk: 46148706,
        annual_revenue_at_risk_usd: '2314319683.26',
      }),
      affected: affectedPage(
        toys.map((toy) => ({ toy, paths: [tracePath(14, 64)] })),
        { total: 27, limit: 5 },
      ),
      flags: {
        items: [flag(2, 'Locked fire exits', factoryRef(64)), flag(1, 'Audit found under-age workers')],
        total: 2,
        limit: 10,
        offset: 0,
      },
    })

    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeInTheDocument()
    await screen.findByLabelText('Summary figures')
    expect(tile('Toys affected')).toHaveTextContent('27of 36 toys')
    expect(tile('Revenue at risk')).toHaveTextContent('$2,314,319,683.26per year')
    expect(tile('Units at risk')).toHaveTextContent('46,148,706per year')
    expect(tile('Flagged suppliers')).toHaveTextContent('1of 49 suppliers')
    expect(tile('Flagged factories')).toHaveTextContent('2')

    const top = screen.getByRole('table', { name: 'Affected toys with the highest revenue at risk' })
    await within(top).findByRole('link', { name: 'TOY-0092' })
    const topRows = within(top).getAllByRole('row').slice(1)
    expect(topRows.map((row) => within(row).getAllByRole('cell').map((cell) => cell.textContent))).toEqual([
      ['TOY-0092', 'Comet Fort', '860,078', '$10,553,157.06', 'Affected1 flagged part'],
      ['TOY-0032', 'Willow Pony', '1,000', '$10,000.00', 'Affected2 flagged parts'],
    ])
    expect(Object.fromEntries(requests['/api/v1/affected-toys']!)).toEqual({ sort: 'revenue', limit: '5' })

    const flags = screen.getByRole('table', { name: 'Active flags' })
    await within(flags).findByText('FAC-0064')
    const flagRows = within(flags).getAllByRole('row').slice(1)
    expect(flagRows.map((row) => within(row).getAllByRole('cell').map((cell) => cell.textContent))).toEqual([
      ['FactoryFAC-0064FAC-0064 plantof SUP-014 Harbor Plastics', 'Dec 8, 2026 by Brightway Toys userLocked fire exits'],
      ['SupplierSUP-014Harbor Plastics', 'Dec 8, 2026 by Brightway Toys userAudit found under-age workers'],
    ])
    expect(Object.fromEntries(requests['/api/v1/flags']!)).toEqual({ active: 'true', limit: '10' })

    expect(screen.getByRole('link', { name: 'All affected toys' })).toHaveAttribute('href', '/affected-toys')
    expect(within(screen.getByRole('main')).getByRole('link', { name: 'Flag history' })).toHaveAttribute(
      'href',
      '/flags',
    )
  })

  it('says how many active flags are not shown', async () => {
    stubDashboard({
      summary: summary({ affected_toy_count: 3 }),
      affected: NO_AFFECTED_TOYS,
      flags: { items: [flag(1, 'Audit found under-age workers')], total: 14, limit: 10, offset: 0 },
    })

    expect(await screen.findByText(/The 10 newest of 14\./)).toBeInTheDocument()
  })

  it('shows an empty state in each of its three parts when nothing is flagged', async () => {
    stubDashboard({ summary: summary(), affected: NO_AFFECTED_TOYS, flags: EMPTY_PAGE })

    expect(await screen.findByText(/Nothing is flagged, so no toy is at risk\./)).toBeInTheDocument()
    expect(tile('Toys affected')).toHaveTextContent('0of 36 toys')
    expect(tile('Revenue at risk')).toHaveTextContent('$0.00')
    expect(await screen.findByText('No toys are affected.')).toBeInTheDocument()
    expect(await screen.findByText('No supplier or factory is flagged.')).toBeInTheDocument()
  })

  it('shows an error for the summary without hiding the tables, and retries', async () => {
    const user = userEvent.setup()
    let fail = true
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      'GET /api/v1/summary': () => (fail ? json(500, { detail: 'Internal server error' }) : json(200, summary())),
      'GET /api/v1/affected-toys': () => json(200, NO_AFFECTED_TOYS),
      'GET /api/v1/flags': () => json(200, EMPTY_PAGE),
    })
    renderApp('/')

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the summary. Internal server error')
    expect(await screen.findByText('No toys are affected.')).toBeInTheDocument()

    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByLabelText('Summary figures')).toBeInTheDocument()
  })
})
