// Toy, trace path and summary bodies shared by the Affected toys and Dashboard tests.
import { HARBOR, flag } from './suppliers'

const pad = (n: number) => String(n).padStart(12, '0')

/** An affected Toy list item. */
export function affectedToy(n: number, overrides: Record<string, unknown> = {}) {
  return {
    id: `aaaaaaaa-0000-4000-8000-${pad(n)}`,
    code: `TOY-${String(n).padStart(4, '0')}`,
    name: `Toy ${n}`,
    retail_price_usd: '10.00',
    units_per_year: 1000,
    annual_revenue_usd: '10000.00',
    part_count: 20,
    affected: true,
    flagged_part_count: 1,
    ...overrides,
  }
}

export function partRef(n: number, name = `part ${n}`) {
  return { id: `cccccccc-0000-4000-8000-${pad(n)}`, code: `PRT-${String(n).padStart(4, '0')}`, name }
}

export function factoryRef(n: number) {
  const code = `FAC-${String(n).padStart(4, '0')}`
  return { id: `dddddddd-0000-4000-8000-${pad(n)}`, code, name: `${code} plant` }
}

export function supplierRef(n: number, name = `Supplier ${n}`) {
  return { id: `bbbbbbbb-0000-4000-8000-${pad(n)}`, code: `SUP-${String(n).padStart(3, '0')}`, name }
}

/** One trace path: part `partNumber` made at factory `factoryNumber` of Harbor
 *  Plastics, hit by one supplier flag unless `overrides` says otherwise. */
export function tracePath(partNumber: number, factoryNumber: number, overrides: Record<string, unknown> = {}) {
  return {
    part: partRef(partNumber),
    quantity: 4,
    source_id: `ffffffff-0000-4000-8000-${pad(partNumber * 1000 + factoryNumber)}`,
    factory: factoryRef(factoryNumber),
    supplier: HARBOR,
    flags: [flag(1, 'Audit found under-age workers')],
    alternate_sources: [],
    ...overrides,
  }
}

type Item = { toy: ReturnType<typeof affectedToy>; paths: unknown[] }

/** The `/affected-toys` body for these items, with totals added up from them. */
export function affectedPage(items: Item[], overrides: Record<string, unknown> = {}) {
  return {
    items,
    total: items.length,
    limit: 50,
    offset: 0,
    totals: {
      toy_count: items.length,
      units_per_year: items.reduce((sum, item) => sum + item.toy.units_per_year, 0),
      annual_revenue_usd: items.reduce((sum, item) => sum + Number(item.toy.annual_revenue_usd), 0).toFixed(2),
    },
    ...overrides,
  }
}

export const NO_AFFECTED_TOYS = affectedPage([])

export const EMPTY_PAGE = { items: [], total: 0, limit: 50, offset: 0 }

export function summary(overrides: Record<string, unknown> = {}) {
  return {
    toy_count: 36,
    affected_toy_count: 0,
    supplier_count: 49,
    flagged_supplier_count: 0,
    flagged_factory_count: 0,
    units_per_year_at_risk: 0,
    annual_revenue_at_risk_usd: '0.00',
    ...overrides,
  }
}
