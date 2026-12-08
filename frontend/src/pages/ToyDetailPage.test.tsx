// Toy detail, through the real app and a stubbed API.
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { setToken } from '../auth/session'
import { FIN_001, json, meOf, renderApp, stubApi } from '../test/helpers'

const TOY_ID = 'aaaaaaaa-0000-4000-8000-000000000032'

const TOY = {
  id: TOY_ID,
  code: 'TOY-0032',
  name: 'Willow Pony',
  retail_price_usd: '24.50',
  units_per_year: 120000,
  annual_revenue_usd: '2940000.00',
  part_count: 2,
  affected: false,
  flagged_part_count: 0,
}

const SUP_014 = { id: 'bbbbbbbb-0000-4000-8000-000000000014', code: 'SUP-014', name: 'Harbor Plastics' }
const SUP_024 = { id: 'bbbbbbbb-0000-4000-8000-000000000024', code: 'SUP-024', name: 'Northfield Works' }

function source(n: number, supplier: typeof SUP_014, flags: unknown[] = []) {
  const code = `FAC-${String(n).padStart(4, '0')}`
  return {
    id: `cccccccc-0000-4000-8000-${String(n).padStart(12, '0')}`,
    unit_cost_usd: `1.${String(n).padStart(2, '0').slice(-2)}`,
    factory: {
      id: `dddddddd-0000-4000-8000-${String(n).padStart(12, '0')}`,
      code,
      name: `${code} plant`,
      city: n === 64 ? 'Penang' : null,
      country: 'Malaysia',
    },
    supplier,
    flags,
  }
}

const SUPPLIER_FLAG = {
  id: 'eeeeeeee-0000-4000-8000-000000000001',
  target: 'supplier',
  reason: 'Audit found under-age workers',
  flagged_at: '2026-12-08T09:30:00Z',
}
const FACTORY_FLAG = {
  id: 'eeeeeeee-0000-4000-8000-000000000002',
  target: 'factory',
  reason: 'Night shift report',
  flagged_at: '2026-12-09T09:30:00Z',
}

const AXLE = { id: 'ffffffff-0000-4000-8000-000000000014', code: 'PRT-0014', name: 'axle assembly' }
const WHEEL = { id: 'ffffffff-0000-4000-8000-000000000020', code: 'PRT-0020', name: 'wheel' }

function line(part: typeof AXLE, quantity: number, sources: ReturnType<typeof source>[]) {
  const hit = sources.filter((s) => s.flags.length > 0).length
  return { part, quantity, affected: hit > 0, has_clean_alternate: hit > 0 && hit < sources.length, sources }
}

function open(bom: ReturnType<typeof line>[]) {
  const flagged = bom.filter((l) => l.affected).length
  setToken('token-001')
  stubApi({
    'GET /api/v1/me': () => json(200, meOf(FIN_001)),
    [`GET /api/v1/toys/${TOY_ID}`]: () =>
      json(200, { ...TOY, affected: flagged > 0, flagged_part_count: flagged, bom }),
  })
  return renderApp(`/toys/${TOY_ID}`)
}

/** The rows of the BOM table that hold a source, without the header row. */
async function bomRows() {
  const table = await screen.findByRole('table', { name: 'Bill of materials' })
  await within(table).findAllByText('PRT-0014')
  return within(table).getAllByRole('row').slice(1)
}

const flaggedRows = (rows: HTMLElement[]) => rows.filter((row) => row.classList.contains('is-flagged'))

describe('Toy detail', () => {
  it('shows the facts and every source of every part when nothing is flagged', async () => {
    open([line(AXLE, 4, [source(64, SUP_014), source(113, SUP_024)]), line(WHEEL, 11, [source(7, SUP_014)])])

    expect(await screen.findByRole('heading', { name: 'Willow Pony' })).toBeInTheDocument()
    const facts = screen.getByLabelText('Toy facts')
    expect(within(facts).getByText('Retail price').nextElementSibling).toHaveTextContent('$24.50')
    expect(within(facts).getByText('Units per year').nextElementSibling).toHaveTextContent('120,000')
    expect(within(facts).getByText('Annual revenue').nextElementSibling).toHaveTextContent('$2,940,000.00')
    expect(within(facts).getByText('Parts').nextElementSibling).toHaveTextContent('2')
    expect(within(facts).getByText('Status').nextElementSibling).toHaveTextContent('Clear')

    const rows = await bomRows()
    expect(rows).toHaveLength(3)
    // One row per source: part, quantity, factory, supplier, unit cost, status.
    expect(within(rows[0]!).getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
      'PRT-0014axle assembly',
      '4',
      'FAC-0064FAC-0064 plantPenang, Malaysia',
      'SUP-014Harbor Plastics',
      '$1.64',
      'Clear',
    ])
    expect(rows[1]).toHaveTextContent('FAC-0113')
    expect(rows[1]).toHaveTextContent('SUP-024Northfield Works')
    expect(rows[2]).toHaveTextContent('PRT-0020wheel')
    expect(rows[2]).toHaveTextContent('Malaysia')

    expect(flaggedRows(rows)).toHaveLength(0)
    expect(screen.queryByText('Flagged')).not.toBeInTheDocument()
    expect(screen.queryByText('Alternate source available')).not.toBeInTheDocument()
    expect(screen.getByText('No source of any part is flagged.')).toBeInTheDocument()
  })

  it('highlights the only source of a flagged part, with the reason and no alternate note', async () => {
    open([line(AXLE, 4, [source(64, SUP_014)]), line(WHEEL, 11, [source(7, SUP_014, [SUPPLIER_FLAG])])])

    const rows = await bomRows()
    expect(flaggedRows(rows)).toEqual([rows[1]])
    expect(within(rows[1]!).getByText('Flagged')).toBeInTheDocument()
    expect(rows[1]).toHaveTextContent('Supplier flagged, Dec 8, 2026: Audit found under-age workers')
    expect(within(rows[0]!).getByText('Clear')).toBeInTheDocument()

    expect(screen.queryByText('Alternate source available')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Toy facts')).toHaveTextContent('Affected1 flagged part')
    expect(screen.getByText('1 flagged source across 1 part.')).toBeInTheDocument()
  })

  it('marks a part with a flagged source and a clean one as having an alternate', async () => {
    open([
      line(AXLE, 4, [source(64, SUP_014, [SUPPLIER_FLAG, FACTORY_FLAG]), source(113, SUP_024)]),
      line(WHEEL, 11, [source(7, SUP_024)]),
    ])

    const rows = await bomRows()
    expect(flaggedRows(rows)).toEqual([rows[0]])

    // The note sits with the part; the flagged source lists both flags, oldest first.
    expect(within(rows[0]!).getByText('Alternate source available')).toBeInTheDocument()
    const reasons = within(rows[0]!).getAllByRole('listitem').map((item) => item.textContent)
    expect(reasons).toEqual([
      'Supplier flagged, Dec 8, 2026: Audit found under-age workers',
      'Factory flagged, Dec 9, 2026: Night shift report',
    ])

    // The clean alternate is its own row, not highlighted, still naming its part.
    expect(rows[1]).toHaveTextContent('PRT-0014')
    expect(rows[1]).toHaveTextContent('FAC-0113')
    expect(within(rows[1]!).getByText('Clear')).toBeInTheDocument()
    expect(within(rows[1]!).queryByText('Alternate source available')).not.toBeInTheDocument()
    expect(within(rows[2]!).queryByText('Alternate source available')).not.toBeInTheDocument()
  })

  it('says the toy was not found for an unknown or foreign id', async () => {
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      [`GET /api/v1/toys/${TOY_ID}`]: () => json(404, { detail: 'Toy not found' }),
    })
    renderApp(`/toys/${TOY_ID}`)

    expect(await screen.findByRole('heading', { name: 'Toy not found' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '← All toys' })).toHaveAttribute('href', '/toys')
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('shows the error and retries', async () => {
    const user = userEvent.setup()
    let calls = 0
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      [`GET /api/v1/toys/${TOY_ID}`]: () =>
        ++calls === 1 ? json(500, { detail: 'Internal server error' }) : json(200, { ...TOY, bom: [] }),
    })
    renderApp(`/toys/${TOY_ID}`)

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load bill of materials.')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('This toy has no parts on record.')).toBeInTheDocument()
  })
})
