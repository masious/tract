// Supplier detail, through the real app and a stubbed API.
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { setToken } from '../auth/session'
import { FIN_001, json, meOf, renderApp, stubApi } from '../test/helpers'
import { FACTORY_ID, HARBOR, SUPPLIER_ID, factory, flag, supplierItem } from '../test/suppliers'

function open(overrides: Record<string, unknown> = {}) {
  const body = {
    ...supplierItem(14, { ...HARBOR, hq_country: 'Vietnam', factory_count: 2, part_count: 7, toy_count: 12 }),
    factories: [
      factory(64, { address_line: '4 Dock Road', city: 'Penang', part_count: 3, toy_count: 9 }),
      factory(113, { toy_count: 1 }),
    ],
    ...overrides,
  }
  setToken('token-001')
  stubApi({
    'GET /api/v1/me': () => json(200, meOf(FIN_001)),
    [`GET /api/v1/suppliers/${SUPPLIER_ID}`]: () => json(200, body),
  })
  return renderApp(`/suppliers/${SUPPLIER_ID}`)
}

async function factoryRows() {
  const table = await screen.findByRole('table', { name: 'Factories' })
  await within(table).findByText('FAC-0064')
  return within(table).getAllByRole('row').slice(1)
}

const cellsOf = (row: HTMLElement) =>
  within(row)
    .getAllByRole('cell')
    .map((cell) => cell.textContent)

describe('Supplier detail', () => {
  it('shows the facts, the factories and a Flag button for each when nothing is flagged', async () => {
    open()

    expect(await screen.findByRole('heading', { name: 'Harbor Plastics' })).toBeInTheDocument()
    const facts = screen.getByLabelText('Supplier facts')
    expect(within(facts).getByText('Status').nextElementSibling).toHaveTextContent('Clear')
    expect(within(facts).getByText('Headquarters').nextElementSibling).toHaveTextContent('Vietnam')
    expect(within(facts).getByText('Factories').nextElementSibling).toHaveTextContent('2')
    expect(within(facts).getByText('Parts').nextElementSibling).toHaveTextContent('7')
    expect(within(facts).getByText('Toys using').nextElementSibling).toHaveTextContent('12')

    const rows = await factoryRows()
    expect(rows.map(cellsOf)).toEqual([
      ['FAC-0064', 'FAC-0064 plant', '4 Dock Road, Penang, Malaysia', '3', '9', 'Clear', 'Flag'],
      ['FAC-0113', 'FAC-0113 plant', 'Malaysia', '2', '1', 'Clear', 'Flag'],
    ])

    expect(screen.getByRole('button', { name: 'Flag supplier' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Flag factory FAC-0064' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Active flag on this supplier')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Affected toys for this supplier' })).toHaveAttribute(
      'href',
      `/affected-toys?supplier_id=${SUPPLIER_ID}`,
    )
  })

  it('shows the supplier flag with who, when and why, and offers Unflag', async () => {
    open({ active_flag: flag(1, 'Audit found under-age workers') })

    const note = await screen.findByLabelText('Active flag on this supplier')
    expect(note).toHaveTextContent('Flagged Dec 8, 2026 by Brightway Toys user: Audit found under-age workers')
    expect(screen.getByLabelText('Supplier facts')).toHaveTextContent('Flagged')
    expect(screen.getByRole('button', { name: 'Unflag supplier' })).toBeInTheDocument()

    // The factories carry no flag of their own; the supplier's covers them.
    const rows = await factoryRows()
    expect(cellsOf(rows[0]!).slice(-2)).toEqual(['Covered by supplier flag', 'Flag'])
  })

  it('shows a factory flag on its row, independent of the supplier', async () => {
    const flagged = factory(64)
    open({
      flagged_factory_count: 1,
      factories: [{ ...flagged, active_flag: flag(2, 'Night shift report', flagged) }, factory(113)],
    })

    const rows = await factoryRows()
    expect(cellsOf(rows[0]!).slice(-2)).toEqual([
      'FlaggedFlagged Dec 8, 2026 by Brightway Toys user: Night shift report',
      'Unflag',
    ])
    expect(cellsOf(rows[1]!).slice(-2)).toEqual(['Clear', 'Flag'])
    expect(screen.getByRole('button', { name: 'Unflag factory FAC-0064' })).toBeInTheDocument()
    expect(FACTORY_ID).toBe(flagged.id)

    expect(screen.getByLabelText('Supplier facts')).toHaveTextContent('1 flagged factory')
    expect(screen.getByRole('button', { name: 'Flag supplier' })).toBeInTheDocument()
  })

  it('says the supplier was not found for an unknown or foreign id', async () => {
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      [`GET /api/v1/suppliers/${SUPPLIER_ID}`]: () => json(404, { detail: 'Supplier not found' }),
    })
    renderApp(`/suppliers/${SUPPLIER_ID}`)

    expect(await screen.findByRole('heading', { name: 'Supplier not found' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '← All suppliers' })).toHaveAttribute('href', '/suppliers')
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /flag/i })).not.toBeInTheDocument()
  })

  it('shows the error and retries', async () => {
    const user = userEvent.setup()
    let calls = 0
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      [`GET /api/v1/suppliers/${SUPPLIER_ID}`]: () =>
        ++calls === 1
          ? json(500, { detail: 'Internal server error' })
          : json(200, { ...supplierItem(14, HARBOR), factories: [] }),
    })
    renderApp(`/suppliers/${SUPPLIER_ID}`)

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load factories.')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('This supplier has no factories on record.')).toBeInTheDocument()
  })
})
