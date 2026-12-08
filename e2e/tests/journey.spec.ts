import { expect, test, type APIRequestContext } from '@playwright/test'

import { FIN_001, FIN_004, clearActiveFlags, confirmSupplierFlag, goTo, openSupplier, signIn, signOut } from './app'

// Seeded facts the journey relies on (spec.md, AC17): FIN-001's TOY-0032 uses
// PRT-0014, which SUP-014 makes and which FAC-0113 of SUP-024 also makes.
const TOY = 'TOY-0032'
const PART = 'PRT-0014'
const SUPPLIER = 'SUP-014'
const ALTERNATE_FACTORY = 'FAC-0113'

async function reset({ request }: { request: APIRequestContext }) {
  await clearActiveFlags(request, FIN_001)
  await clearActiveFlags(request, FIN_004)
}

test.beforeEach(reset)
test.afterEach(reset)

test('AC24: sign in, open a toy, flag its supplier, trace the affected toys, unflag', async ({ page }) => {
  const reason = `Audit finding ${Date.now()}`
  const clearedReason = `Remediation verified ${Date.now()}`

  await signIn(page, FIN_001)

  // Open a toy and see its parts, factories and suppliers.
  await goTo(page, 'Toys')
  await page.getByRole('searchbox', { name: 'Search toys' }).fill(TOY)
  await page.getByRole('table', { name: 'Toys' }).getByRole('link', { name: TOY, exact: true }).click()
  const bom = page.getByRole('table', { name: 'Bill of materials' })
  const partRows = bom.getByRole('row').filter({ hasText: PART })
  await expect(partRows.filter({ hasText: SUPPLIER })).toHaveCount(1)
  await expect(partRows.filter({ hasText: ALTERNATE_FACTORY })).toHaveCount(1)
  await expect(page.getByText('No source of any part is flagged.')).toBeVisible()

  // Flag the supplier of that part, with a reason.
  await partRows.getByRole('link', { name: SUPPLIER, exact: true }).click()
  await confirmSupplierFlag(page, 'Flag', reason)
  await expect(page.getByRole('button', { name: 'Unflag supplier' })).toBeVisible()
  await expect(page.getByLabel('Active flag on this supplier')).toContainText(reason)

  // The affected toys, and the path from the toy's part to the flag.
  await page.getByRole('link', { name: 'Affected toys for this supplier' }).click()
  await expect(page.getByLabel('Totals')).not.toContainText('Toys affected0')
  const affected = page.getByRole('table', { name: 'Affected toys' })
  await expect(affected.getByRole('link', { name: TOY, exact: true })).toBeVisible()
  await page.getByRole('button', { name: `Show trace for ${TOY}` }).click()
  const path = page
    .getByRole('list', { name: `Trace paths for ${TOY}` })
    .locator('.trace__path')
    .filter({ hasText: PART })
  await expect(path).toHaveCount(1)
  await expect(path).toContainText(SUPPLIER)
  await expect(path).toContainText(reason)
  await expect(path).toContainText('Alternate source available')
  await expect(path).toContainText(ALTERNATE_FACTORY)

  // The toy itself now shows the flagged source and its reason.
  await affected.getByRole('link', { name: TOY, exact: true }).click()
  const flaggedRow = page
    .getByRole('table', { name: 'Bill of materials' })
    .getByRole('row')
    .filter({ hasText: PART })
    .filter({ hasText: SUPPLIER })
  await expect(flaggedRow).toContainText('Flagged')
  await expect(flaggedRow).toContainText(reason)

  await goTo(page, 'Dashboard')
  await expect(page.getByRole('table', { name: 'Active flags' })).toContainText(SUPPLIER)

  // Unflag: nothing is affected any more, and the flag stays in the history.
  await openSupplier(page, SUPPLIER)
  await confirmSupplierFlag(page, 'Unflag', clearedReason)
  await expect(page.getByRole('button', { name: 'Flag supplier', exact: true })).toBeVisible()

  await goTo(page, 'Affected toys')
  await expect(page.getByText('No toys are affected.', { exact: false })).toBeVisible()

  await goTo(page, 'Flag history')
  const record = page.getByRole('table', { name: 'Flags' }).getByRole('row').filter({ hasText: reason })
  await expect(record).toHaveCount(1)
  await expect(record).toContainText(SUPPLIER)
  await expect(record).toContainText(clearedReason)
})

test("AC25: a second finisher sees none of the first one's flags or affected toys", async ({ page }) => {
  const reason = `Audit finding ${Date.now()}`

  // FIN-001 flags a supplier and sees what it affects.
  await signIn(page, FIN_001)
  await openSupplier(page, SUPPLIER)
  await confirmSupplierFlag(page, 'Flag', reason)
  await goTo(page, 'Affected toys')
  await expect(page.getByRole('table', { name: 'Affected toys' }).getByRole('link', { name: TOY, exact: true })).toBeVisible()

  await signOut(page)
  await signIn(page, FIN_004)

  // Dashboard: nothing flagged, nothing at risk.
  await expect(page.getByText('Nothing is flagged, so no toy is at risk.')).toBeVisible()
  await expect(page.getByText('No supplier or factory is flagged.')).toBeVisible()

  // Affected toys: none, with or without the trace.
  await goTo(page, 'Affected toys')
  await expect(page.getByText('No toys are affected.', { exact: false })).toBeVisible()
  await expect(page.getByLabel('Totals')).toContainText('Toys affected0')

  // Flag history: FIN-001's flag is not there, and nothing is active.
  await goTo(page, 'Flag history')
  await expect(page.getByRole('table', { name: 'Flags' })).not.toHaveAttribute('data-state', 'loading')
  await expect(page.getByText(reason)).toHaveCount(0)
  await page.getByLabel('Status').selectOption({ label: 'Active' })
  await expect(page.getByText('No flags match this search and filter.')).toBeVisible()

  // FIN-004 has its own copy of the same supplier, and it is clear.
  await openSupplier(page, SUPPLIER)
  await expect(page.getByRole('button', { name: 'Flag supplier', exact: true })).toBeVisible()
  await expect(page.getByLabel('Active flag on this supplier')).toHaveCount(0)
  await expect(page.getByText(reason)).toHaveCount(0)

  // Back as FIN-001 the flag is still there: the empty screens above were isolation, not a lost flag.
  await signOut(page)
  await signIn(page, FIN_001)
  await expect(page.getByRole('table', { name: 'Active flags' })).toContainText(reason)
})
