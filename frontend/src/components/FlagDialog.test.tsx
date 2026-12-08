// The flag and unflag dialog, opened from Supplier detail in the real app
// against a stubbed API that remembers what was flagged.
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { setToken } from '../auth/session'
import { FIN_001, json, meOf, renderApp, stubApi } from '../test/helpers'
import { FACTORY_ID, HARBOR, SUPPLIER_ID, factory, flag, supplierItem } from '../test/suppliers'

const TOY_ID = 'aaaaaaaa-0000-4000-8000-000000000032'
const FAC_64 = factory(64, { toy_count: 1 })
const FAC_64_REF = { id: FAC_64.id, code: FAC_64.code, name: FAC_64.name }

type Flag = ReturnType<typeof flag>
type Write = { path: string; body: unknown }

/** A small API with one supplier, one factory and one toy that uses them.
 *  `failures` makes that many writes fail first. */
function stubWorld(start: { supplierFlag?: Flag; factoryFlag?: Flag; failures?: number } = {}) {
  const state = {
    supplierFlag: start.supplierFlag ?? null,
    factoryFlag: start.factoryFlag ?? null,
    failures: start.failures ?? 0,
    writes: [] as Write[],
  }

  const write = (apply: (reason: string) => unknown, created: boolean) => async (request: Request) => {
    const body = (await request.json()) as { reason: string }
    state.writes.push({ path: new URL(request.url).pathname, body })
    if (state.failures > 0) {
      state.failures -= 1
      return json(500, { detail: 'Internal server error' })
    }
    return json(created ? 201 : 200, apply(body.reason))
  }

  setToken('token-001')
  stubApi({
    'GET /api/v1/me': () => json(200, meOf(FIN_001)),
    [`GET /api/v1/suppliers/${SUPPLIER_ID}`]: () =>
      json(200, {
        ...supplierItem(14, { ...HARBOR, factory_count: 1, toy_count: 27 }),
        active_flag: state.supplierFlag,
        flagged_factory_count: state.factoryFlag ? 1 : 0,
        factories: [{ ...FAC_64, active_flag: state.factoryFlag }],
      }),
    [`POST /api/v1/suppliers/${SUPPLIER_ID}/flag`]: write((reason) => (state.supplierFlag = flag(1, reason)), true),
    [`POST /api/v1/suppliers/${SUPPLIER_ID}/unflag`]: write((reason) => {
      const cleared = { ...state.supplierFlag, cleared_reason: reason, active: false }
      state.supplierFlag = null
      return cleared
    }, false),
    [`POST /api/v1/factories/${FACTORY_ID}/flag`]: write(
      (reason) => (state.factoryFlag = flag(2, reason, FAC_64_REF)),
      true,
    ),
    [`POST /api/v1/factories/${FACTORY_ID}/unflag`]: write((reason) => {
      const cleared = { ...state.factoryFlag, cleared_reason: reason, active: false }
      state.factoryFlag = null
      return cleared
    }, false),
    [`GET /api/v1/toys/${TOY_ID}`]: () => {
      const flags = [state.supplierFlag, state.factoryFlag]
        .filter((f) => f !== null)
        .map((f) => ({ id: f.id, target: f.target, reason: f.reason, flagged_at: f.flagged_at }))
      const hit = flags.length > 0
      return json(200, {
        id: TOY_ID,
        code: 'TOY-0032',
        name: 'Willow Pony',
        retail_price_usd: '24.50',
        units_per_year: 120000,
        annual_revenue_usd: '2940000.00',
        part_count: 1,
        affected: hit,
        flagged_part_count: hit ? 1 : 0,
        bom: [
          {
            part: { id: 'ffffffff-0000-4000-8000-000000000014', code: 'PRT-0014', name: 'axle assembly' },
            quantity: 4,
            affected: hit,
            has_clean_alternate: false,
            sources: [
              {
                id: 'cccccccc-0000-4000-8000-000000000064',
                unit_cost_usd: '1.64',
                factory: { ...FAC_64_REF, city: null, country: 'Malaysia' },
                supplier: HARBOR,
                flags,
              },
            ],
          },
        ],
      })
    },
  })
  return state
}

async function openDialog(user: ReturnType<typeof userEvent.setup>, button: string, title: string) {
  await user.click(await screen.findByRole('button', { name: button }))
  return screen.getByRole('dialog', { name: title })
}

describe('Flag dialog', () => {
  it('names the target, says how many toys use it, and starts in the reason', async () => {
    const user = userEvent.setup()
    stubWorld()
    renderApp(`/suppliers/${SUPPLIER_ID}`)

    const dialog = await openDialog(user, 'Flag supplier', 'Flag supplier SUP-014')
    expect(dialog).toHaveTextContent('Harbor Plastics')
    expect(dialog).toHaveTextContent('27 toys use this supplier. Flagging it marks all of them as affected.')
    expect(within(dialog).getByRole('textbox', { name: 'Reason for the flag' })).toHaveFocus()
  })

  it('keeps confirm disabled for an empty and a whitespace-only reason', async () => {
    const user = userEvent.setup()
    const state = stubWorld()
    renderApp(`/suppliers/${SUPPLIER_ID}`)

    const dialog = await openDialog(user, 'Flag supplier', 'Flag supplier SUP-014')
    const confirm = within(dialog).getByRole('button', { name: 'Flag supplier' })
    const reason = within(dialog).getByRole('textbox', { name: 'Reason for the flag' })
    expect(confirm).toBeDisabled()

    await user.type(reason, '   \n  ')
    expect(confirm).toBeDisabled()
    // Enter in a form cannot get past the disabled button either.
    await user.keyboard('{Enter}')
    expect(state.writes).toEqual([])

    await user.type(reason, 'x')
    expect(confirm).toBeEnabled()

    await user.clear(reason)
    expect(confirm).toBeDisabled()
  })

  it('flags a supplier: sends the trimmed reason, closes, and the screen shows the flag', async () => {
    const user = userEvent.setup()
    const state = stubWorld()
    renderApp(`/suppliers/${SUPPLIER_ID}`)

    const dialog = await openDialog(user, 'Flag supplier', 'Flag supplier SUP-014')
    await user.type(within(dialog).getByRole('textbox'), '  Audit found under-age workers  ')
    await user.click(within(dialog).getByRole('button', { name: 'Flag supplier' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(state.writes).toEqual([
      { path: `/api/v1/suppliers/${SUPPLIER_ID}/flag`, body: { reason: 'Audit found under-age workers' } },
    ])

    // Refetched before the dialog closed: no reload, no stale button.
    const unflag = screen.getByRole('button', { name: 'Unflag supplier' })
    expect(unflag).toHaveFocus()
    expect(screen.getByLabelText('Active flag on this supplier')).toHaveTextContent('Audit found under-age workers')
    expect(screen.getByLabelText('Supplier facts')).toHaveTextContent('Flagged')
    expect(screen.queryByRole('button', { name: 'Flag supplier' })).not.toBeInTheDocument()
  })

  it('unflags a factory: shows the flag being cleared, sends the reason, and the row returns to clear', async () => {
    const user = userEvent.setup()
    const state = stubWorld({ factoryFlag: flag(2, 'Night shift report', FAC_64_REF) })
    renderApp(`/suppliers/${SUPPLIER_ID}`)

    const dialog = await openDialog(user, 'Unflag factory FAC-0064', 'Unflag factory FAC-0064')
    expect(dialog).toHaveTextContent('1 toy uses this factory.')
    expect(dialog).toHaveTextContent('Flagged Dec 8, 2026 by Brightway Toys user: Night shift report')
    const confirm = within(dialog).getByRole('button', { name: 'Unflag factory' })
    expect(confirm).toBeDisabled()

    await user.type(within(dialog).getByRole('textbox', { name: 'Reason for clearing the flag' }), 'Re-audit passed')
    await user.click(confirm)

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(state.writes).toEqual([
      { path: `/api/v1/factories/${FACTORY_ID}/unflag`, body: { reason: 'Re-audit passed' } },
    ])
    expect(screen.getByRole('button', { name: 'Flag factory FAC-0064' })).toBeInTheDocument()
    expect(screen.queryByText(/Night shift report/)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Supplier facts')).toHaveTextContent('Clear')
  })

  it('shows the server error when the call fails, stays open, and can be tried again', async () => {
    const user = userEvent.setup()
    const state = stubWorld({ failures: 1 })
    renderApp(`/suppliers/${SUPPLIER_ID}`)

    const dialog = await openDialog(user, 'Flag supplier', 'Flag supplier SUP-014')
    await user.type(within(dialog).getByRole('textbox'), 'Audit failed')
    await user.click(within(dialog).getByRole('button', { name: 'Flag supplier' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'The supplier was not flagged. Internal server error',
    )
    // Nothing changed behind the dialog, and the reason is still there.
    expect(within(dialog).getByRole('textbox')).toHaveValue('Audit failed')
    expect(screen.queryByLabelText('Active flag on this supplier')).not.toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Flag supplier' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(state.writes).toHaveLength(2)
    expect(screen.getByRole('button', { name: 'Unflag supplier' })).toBeInTheDocument()
  })

  it('closes on Cancel and on Escape without sending anything', async () => {
    const user = userEvent.setup()
    const state = stubWorld()
    renderApp(`/suppliers/${SUPPLIER_ID}`)

    let dialog = await openDialog(user, 'Flag supplier', 'Flag supplier SUP-014')
    await user.type(within(dialog).getByRole('textbox'), 'Audit failed')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Flag supplier' })).toHaveFocus()

    // Reopened, the reason typed before is gone.
    dialog = await openDialog(user, 'Flag supplier', 'Flag supplier SUP-014')
    expect(within(dialog).getByRole('textbox')).toHaveValue('')
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(state.writes).toEqual([])
  })

  it('makes a toy that was already on screen show as affected, with no manual refresh', async () => {
    const user = userEvent.setup()
    stubWorld()
    const { router } = renderApp(`/toys/${TOY_ID}`)

    // The toy is fetched and cached while nothing is flagged.
    expect(await screen.findByText('No source of any part is flagged.')).toBeInTheDocument()
    expect(screen.getByLabelText('Toy facts')).toHaveTextContent('Clear')

    // From its bill of materials to the supplier, and flag it.
    await user.click(screen.getByRole('link', { name: 'SUP-014' }))
    const dialog = await openDialog(user, 'Flag supplier', 'Flag supplier SUP-014')
    await user.type(within(dialog).getByRole('textbox'), 'Audit found under-age workers')
    await user.click(within(dialog).getByRole('button', { name: 'Flag supplier' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    // Back on the toy, well inside the 30 seconds its data would stay fresh.
    await act(() => router.navigate(-1))
    expect(await screen.findByText('1 flagged source across 1 part.')).toBeInTheDocument()
    expect(screen.getByLabelText('Toy facts')).toHaveTextContent('Affected1 flagged part')
    expect(screen.getByRole('table', { name: 'Bill of materials' })).toHaveTextContent(
      'Supplier flagged, Dec 8, 2026: Audit found under-age workers',
    )
  })
})
