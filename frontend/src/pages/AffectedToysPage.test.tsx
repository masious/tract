// Affected toys, through the real app and a stubbed API.
import { act, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { setToken } from '../auth/session'
import {
  NO_AFFECTED_TOYS,
  affectedPage,
  affectedToy,
  factoryRef,
  supplierRef,
  tracePath,
} from '../test/affected'
import { FIN_001, json, meOf, renderApp, stubApi } from '../test/helpers'
import { HARBOR, SUPPLIER_ID, factory, flag, supplierItem } from '../test/suppliers'

const PONY = affectedToy(32, {
  name: 'Willow Pony',
  units_per_year: 860078,
  annual_revenue_usd: '10553157.06',
  flagged_part_count: 2,
})

/** Signs in and answers `/affected-toys` with `body`. Returns the query string of each such request. */
function stubAffected(body: unknown, path = '/affected-toys') {
  const requests: URLSearchParams[] = []
  setToken('token-001')
  stubApi({
    'GET /api/v1/me': () => json(200, meOf(FIN_001)),
    'GET /api/v1/affected-toys': (request) => {
      requests.push(new URL(request.url).searchParams)
      return json(200, body)
    },
    'GET /api/v1/suppliers': () =>
      json(200, { items: [supplierItem(1), supplierItem(14, HARBOR)], total: 2, limit: 200, offset: 0 }),
    [`GET /api/v1/suppliers/${SUPPLIER_ID}`]: () =>
      json(200, { ...supplierItem(14, HARBOR), factories: [factory(64), factory(113)] }),
  })
  return { requests, ...renderApp(path) }
}

const lastOf = (requests: URLSearchParams[]) => Object.fromEntries(requests[requests.length - 1] ?? [])

/** Opens the trace of a toy and returns its paths, one element each. */
async function openTrace(code: string) {
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: `Show trace for ${code}` }))
  const trace = screen.getByRole('list', { name: `Trace paths for ${code}` })
  return Array.from(trace.querySelectorAll<HTMLElement>(':scope > li'))
}

/** The four steps of a path, in order, without the arrows between them. */
const stepsOf = (path: HTMLElement) =>
  Array.from(path.querySelectorAll<HTMLElement>('.trace__step')).map((step) => step.textContent)

describe('Affected toys', () => {
  it('shows the totals bar and one row per toy, with the trace closed', async () => {
    const { requests } = stubAffected(
      affectedPage([
        { toy: PONY, paths: [tracePath(14, 64), tracePath(20, 64)] },
        { toy: affectedToy(40), paths: [tracePath(14, 64)] },
      ]),
    )

    const row = (await screen.findByRole('link', { name: 'TOY-0032' })).closest('tr')!
    expect(within(row).getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
      'TOY-0032',
      'Willow Pony',
      '860,078',
      '$10,553,157.06',
      '2',
      '2',
      'Show trace for TOY-0032',
    ])

    const totals = screen.getByLabelText('Totals')
    expect(within(totals).getByText('Toys affected').nextElementSibling).toHaveTextContent('2')
    expect(within(totals).getByText('Units per year at risk').nextElementSibling).toHaveTextContent('861,078')
    expect(within(totals).getByText('Revenue at risk').nextElementSibling).toHaveTextContent('$10,563,157.06')

    expect(screen.getByRole('button', { name: 'Show trace for TOY-0032' })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('list', { name: 'Trace paths for TOY-0032' })).not.toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('1–2 of 2 affected toys')
    expect(lastOf(requests)).toEqual({ limit: '50', offset: '0' })
  })

  it('draws a single path as part → factory → supplier → flag, and closes it again', async () => {
    const user = userEvent.setup()
    stubAffected(affectedPage([{ toy: PONY, paths: [tracePath(14, 64)] }]))

    const paths = await openTrace('TOY-0032')
    expect(paths).toHaveLength(1)
    expect(stepsOf(paths[0]!)).toEqual([
      'PartPRT-0014part 144 per toy',
      'FactoryFAC-0064FAC-0064 plant',
      'SupplierSUP-014Harbor Plastics',
      'FlagSupplier flagged Dec 8, 2026 by Brightway Toys user: Audit found under-age workers',
    ])
    // Read as one line, the steps are joined by arrows in that order.
    expect(paths[0]!.querySelector('.trace__steps')!.textContent).toMatch(
      /PRT-0014.*→.*FAC-0064.*→.*SUP-014.*→.*Supplier flagged/,
    )
    expect(within(paths[0]!).getByRole('link', { name: 'SUP-014' })).toHaveAttribute(
      'href',
      `/suppliers/${SUPPLIER_ID}`,
    )

    const toggle = screen.getByRole('button', { name: 'Hide trace for TOY-0032' })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await user.click(toggle)
    expect(screen.queryByRole('list', { name: 'Trace paths for TOY-0032' })).not.toBeInTheDocument()
  })

  it('draws every path of a toy that has several, in the order the API gives', async () => {
    stubAffected(
      affectedPage([
        {
          toy: PONY,
          paths: [
            tracePath(14, 64),
            tracePath(14, 113),
            tracePath(20, 7, { supplier: supplierRef(3), flags: [flag(2, 'Unsafe dormitories', factoryRef(7))] }),
          ],
        },
        { toy: affectedToy(40), paths: [tracePath(14, 64)] },
      ]),
    )

    const paths = await openTrace('TOY-0032')
    expect(paths.map((path) => stepsOf(path).slice(0, 3))).toEqual([
      ['PartPRT-0014part 144 per toy', 'FactoryFAC-0064FAC-0064 plant', 'SupplierSUP-014Harbor Plastics'],
      ['PartPRT-0014part 144 per toy', 'FactoryFAC-0113FAC-0113 plant', 'SupplierSUP-014Harbor Plastics'],
      ['PartPRT-0020part 204 per toy', 'FactoryFAC-0007FAC-0007 plant', 'SupplierSUP-003Supplier 3'],
    ])
    expect(stepsOf(paths[2]!)[3]).toBe('FlagFactory flagged Dec 8, 2026 by Brightway Toys user: Unsafe dormitories')
    // The other toy stays closed.
    expect(screen.getByRole('button', { name: 'Show trace for TOY-0040' })).toHaveAttribute('aria-expanded', 'false')
  })

  it('names both flags on a path hit by a factory flag and a supplier flag', async () => {
    stubAffected(
      affectedPage([
        {
          toy: PONY,
          paths: [
            tracePath(14, 64, {
              flags: [flag(1, 'Audit found under-age workers'), flag(2, 'Locked fire exits', factoryRef(64))],
            }),
          ],
        },
      ]),
    )

    const [path] = await openTrace('TOY-0032')
    const flagStep = path!.querySelector<HTMLElement>('.trace__step--flag')!
    expect(within(flagStep).getByText('2 flags')).toBeInTheDocument()
    expect(within(flagStep).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Supplier flagged Dec 8, 2026 by Brightway Toys user: Audit found under-age workers',
      'Factory flagged Dec 8, 2026 by Brightway Toys user: Locked fire exits',
    ])
  })

  it('notes the alternate sources of a path, and says so when there is none', async () => {
    stubAffected(
      affectedPage([
        {
          toy: PONY,
          paths: [
            tracePath(14, 64, {
              alternate_sources: [
                {
                  source_id: 'ffffffff-0000-4000-8000-000000000999',
                  factory: factoryRef(113),
                  supplier: supplierRef(20, 'Lakeside Moulding'),
                },
              ],
            }),
            tracePath(20, 64),
          ],
        },
      ]),
    )

    const [withAlternate, without] = await openTrace('TOY-0032')
    const alternates = withAlternate!.querySelector<HTMLElement>('.trace__alternates')!
    expect(within(alternates).getByText('Alternate source available')).toBeInTheDocument()
    expect(within(alternates).getByRole('listitem')).toHaveTextContent(
      'FAC-0113 FAC-0113 plant, supplier SUP-020 Lakeside Moulding',
    )
    expect(within(alternates).getByRole('link', { name: 'SUP-020' })).toHaveAttribute(
      'href',
      '/suppliers/bbbbbbbb-0000-4000-8000-000000000020',
    )

    expect(within(without!).queryByText('Alternate source available')).not.toBeInTheDocument()
    expect(without).toHaveTextContent('No alternate source: every source of this part is flagged.')
  })

  it('lands pre-filtered from the supplier link and filters on by factory', async () => {
    const user = userEvent.setup()
    const { requests, router } = stubAffected(
      affectedPage([{ toy: PONY, paths: [tracePath(14, 64)] }]),
      `/affected-toys?supplier_id=${SUPPLIER_ID}`,
    )

    await screen.findByRole('link', { name: 'TOY-0032' })
    expect(lastOf(requests)).toEqual({ supplier_id: SUPPLIER_ID, limit: '50', offset: '0' })
    await screen.findByRole('option', { name: 'SUP-014 · Harbor Plastics' })
    expect(screen.getByRole('combobox', { name: 'Supplier' })).toHaveValue(SUPPLIER_ID)
    expect(screen.getByText(/cover only what runs through the chosen supplier/)).toBeInTheDocument()

    const factoryId = factory(113).id
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Factory' }),
      await screen.findByRole('option', { name: 'FAC-0113 · FAC-0113 plant' }),
    )
    expect(router.state.location.search).toBe(`?supplier_id=${SUPPLIER_ID}&factory_id=${factoryId}`)
    await screen.findByText(/chosen factory/)
    expect(lastOf(requests)).toEqual({
      supplier_id: SUPPLIER_ID,
      factory_id: factoryId,
      limit: '50',
      offset: '0',
    })

    // Another supplier drops the factory, which is not one of its own.
    await user.selectOptions(screen.getByRole('combobox', { name: 'Supplier' }), 'SUP-001 · Supplier 1')
    expect(router.state.location.search).toBe(`?supplier_id=${supplierItem(1).id}`)

    await act(() => router.navigate(-1))
    expect(router.state.location.search).toBe(`?supplier_id=${SUPPLIER_ID}&factory_id=${factoryId}`)
    expect(screen.getByRole('combobox', { name: 'Factory' })).toHaveValue(factoryId)
  })

  it('offers the factories of the supplier behind a link that names only a factory', async () => {
    const factoryId = factory(64).id
    const { requests } = stubAffected(
      affectedPage([{ toy: PONY, paths: [tracePath(14, 64)] }]),
      `/affected-toys?factory_id=${factoryId}&supplier_id=not-an-id`,
    )

    await screen.findByRole('option', { name: 'FAC-0064 · FAC-0064 plant' })
    expect(lastOf(requests)).toEqual({ factory_id: factoryId, limit: '50', offset: '0' })
    expect(screen.getByRole('combobox', { name: 'Factory' })).toHaveValue(factoryId)
    expect(screen.getByRole('combobox', { name: 'Supplier' })).toHaveValue('')
  })

  it('says that nothing is affected when there are no flags, with totals of zero', async () => {
    stubAffected(NO_AFFECTED_TOYS)

    expect(
      await screen.findByText('No toys are affected. No supplier or factory that makes their parts is flagged.'),
    ).toBeInTheDocument()
    const totals = screen.getByLabelText('Totals')
    expect(within(totals).getByText('Toys affected').nextElementSibling).toHaveTextContent('0')
    expect(within(totals).getByText('Revenue at risk').nextElementSibling).toHaveTextContent('$0.00')
    expect(screen.getByRole('combobox', { name: 'Factory' })).toBeDisabled()
  })

  it('says that nothing matches when a filter leaves no toy', async () => {
    stubAffected(NO_AFFECTED_TOYS, `/affected-toys?supplier_id=${SUPPLIER_ID}`)

    expect(await screen.findByText('No affected toy matches this search and filter.')).toBeInTheDocument()
  })

  it('shows the error state and retries', async () => {
    const user = userEvent.setup()
    let fail = true
    setToken('token-001')
    stubApi({
      'GET /api/v1/me': () => json(200, meOf(FIN_001)),
      'GET /api/v1/suppliers': () => json(200, { items: [], total: 0, limit: 200, offset: 0 }),
      'GET /api/v1/affected-toys': () =>
        fail
          ? json(500, { detail: 'Internal server error' })
          : json(200, affectedPage([{ toy: PONY, paths: [tracePath(14, 64)] }])),
    })
    renderApp('/affected-toys')

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load affected toys. Internal server error')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: 'TOY-0032' })).toBeInTheDocument()
  })
})
