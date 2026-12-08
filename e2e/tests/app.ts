import { expect, type APIRequestContext, type Page } from '@playwright/test'

/** The two finishers the suite signs in as, as the login dropdown names them. */
export const FIN_001 = { code: 'FIN-001', name: 'Brightwell Toys' } as const
export const FIN_004 = { code: 'FIN-004', name: 'Arbor & Finch' } as const
export type Finisher = typeof FIN_001 | typeof FIN_004

const API = '/api/v1'

interface ActiveFlag {
  target: 'supplier' | 'factory'
  supplier: { id: string }
  factory: { id: string } | null
}

/** Clears every active flag of a finisher through the API, so a test starts and
 *  ends with nothing flagged whatever an earlier run or a person left behind.
 *  Cleared flags stay in the history, as they always do. */
export async function clearActiveFlags(request: APIRequestContext, finisher: Finisher) {
  const finishers: { id: string; code: string }[] = await (await request.get(`${API}/auth/finishers`)).json()
  const id = finishers.find((item) => item.code === finisher.code)?.id
  expect(id, `${finisher.code} is seeded`).toBeTruthy()

  const login = await request.post(`${API}/auth/login`, { data: { finisher_id: id } })
  expect(login.ok()).toBeTruthy()
  const headers = { Authorization: `Bearer ${(await login.json()).access_token}` }

  const flags = await request.get(`${API}/flags`, { headers, params: { active: true, limit: 200 } })
  expect(flags.ok()).toBeTruthy()
  for (const flag of (await flags.json()).items as ActiveFlag[]) {
    const path =
      flag.target === 'factory' ? `factories/${flag.factory?.id}/unflag` : `suppliers/${flag.supplier.id}/unflag`
    const cleared = await request.post(`${API}/${path}`, { headers, data: { reason: 'Reset by the end-to-end suite' } })
    expect(cleared.ok()).toBeTruthy()
  }
}

/** From the login screen to the dashboard of the chosen finisher. */
export async function signIn(page: Page, finisher: Finisher) {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await page.getByLabel('Finisher').selectOption({ label: `${finisher.name} (${finisher.code})` })
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByTestId('finisher-name')).toHaveText(finisher.name)
}

export async function signOut(page: Page) {
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
}

/** Main navigation, by the label of the link. */
export async function goTo(page: Page, label: 'Dashboard' | 'Toys' | 'Suppliers' | 'Affected toys' | 'Flag history') {
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: label, exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: label, exact: true })).toBeVisible()
}

/** Suppliers list, search, open the supplier's own screen. */
export async function openSupplier(page: Page, code: string) {
  await goTo(page, 'Suppliers')
  await page.getByRole('searchbox', { name: 'Search suppliers' }).fill(code)
  await page.getByRole('table', { name: 'Suppliers' }).getByRole('link', { name: code, exact: true }).click()
  await expect(page.getByText(code, { exact: true })).toBeVisible()
}

/** On a supplier's screen: open the flag or unflag dialog, give the reason, confirm. */
export async function confirmSupplierFlag(page: Page, action: 'Flag' | 'Unflag', reason: string) {
  await page.getByRole('button', { name: `${action} supplier`, exact: true }).click()
  const dialog = page.getByRole('dialog')
  const confirm = dialog.getByRole('button', { name: `${action} supplier`, exact: true })
  // The dialog requires a reason before it will confirm.
  await expect(confirm).toBeDisabled()
  await dialog.getByRole('textbox').fill(reason)
  await confirm.click()
  await expect(dialog).toBeHidden()
}
