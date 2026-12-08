import { expect, test } from '@playwright/test'

// AC26 is met by `docker compose up` itself. This checks what it must leave
// behind, through the one port the stack publishes for the app.
test('AC26: the compose stack serves a migrated, seeded, working app', async ({ page, request }) => {
  const health = await request.get('/api/v1/health')
  expect(health.status()).toBe(200)
  expect(await health.json()).toEqual({ status: 'ok' })

  // Migrated and seeded: the eight finishers of toy_data/finishers.csv.
  const finishers: { code: string }[] = await (await request.get('/api/v1/auth/finishers')).json()
  expect(finishers.map((finisher) => finisher.code)).toEqual(
    ['FIN-001', 'FIN-002', 'FIN-003', 'FIN-004', 'FIN-005', 'FIN-006', 'FIN-007', 'FIN-008'],
  )

  // The API is reachable only as the app's own origin, and needs a token.
  expect((await request.get('/api/v1/toys')).status()).toBe(401)

  // The built SPA answers on a deep link and offers every finisher.
  await page.goto('/suppliers')
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await expect(page.getByLabel('Finisher').getByRole('option')).toHaveCount(9)
})
