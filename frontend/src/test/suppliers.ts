// Supplier, factory and flag bodies shared by the supplier screen tests.
import { FIN_001, meOf } from './helpers'

export const SUPPLIER_ID = 'bbbbbbbb-0000-4000-8000-000000000014'
export const FACTORY_ID = 'dddddddd-0000-4000-8000-000000000064'

const pad = (n: number) => String(n).padStart(12, '0')

export function supplierItem(n: number, overrides: Record<string, unknown> = {}) {
  return {
    id: `bbbbbbbb-0000-4000-8000-${pad(n)}`,
    code: `SUP-${String(n).padStart(3, '0')}`,
    name: `Supplier ${n}`,
    hq_country: 'Poland',
    factory_count: 2,
    part_count: 4,
    toy_count: 6,
    active_flag: null,
    flagged_factory_count: 0,
    ...overrides,
  }
}

export function factory(n: number, overrides: Record<string, unknown> = {}) {
  const code = `FAC-${String(n).padStart(4, '0')}`
  return {
    id: `dddddddd-0000-4000-8000-${pad(n)}`,
    code,
    name: `${code} plant`,
    address_line: null,
    city: null,
    country: 'Malaysia',
    part_count: 2,
    toy_count: 5,
    active_flag: null,
    ...overrides,
  }
}

export const HARBOR = { id: SUPPLIER_ID, code: 'SUP-014', name: 'Harbor Plastics' }

/** A full Flag, on the supplier unless `factoryRef` names one of its factories. */
export function flag(
  n: number,
  reason: string,
  factoryRef: { id: string; code: string; name: string } | null = null,
) {
  return {
    id: `eeeeeeee-0000-4000-8000-${pad(n)}`,
    target: factoryRef ? 'factory' : 'supplier',
    supplier: HARBOR,
    factory: factoryRef,
    reason,
    flagged_by: meOf(FIN_001).user,
    flagged_at: '2026-12-08T09:30:00Z',
    cleared_reason: null,
    cleared_by: null,
    cleared_at: null,
    active: true,
  }
}
