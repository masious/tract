import { useQuery } from '@tanstack/react-query'
import { Link, useLocation } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import { BoolFilter } from '../components/BoolFilter'
import { DataTable, type Column } from '../components/DataTable'
import { PageHeader } from '../components/PageHeader'
import { Pagination } from '../components/Pagination'
import { SearchBox } from '../components/SearchBox'
import { StatusBadge } from '../components/StatusBadge'
import { formatNumber } from '../lib/format'
import { PAGE_SIZE, useListParams } from '../lib/listParams'

type Supplier = Schemas['SupplierItem']

/** Every supplier behind the finisher's parts, with search, the flagged filter and paging in the URL. */
export function SuppliersPage() {
  const { q, offset, filter: flagged, setQ, setOffset, setFilter } = useListParams('flagged')
  const { search } = useLocation()

  const suppliers = useQuery({
    queryKey: ['suppliers', 'list', { q, flagged, offset }],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/suppliers', {
          params: { query: { q: q || undefined, flagged, limit: PAGE_SIZE, offset } },
        }),
      ),
  })

  const columns: Column<Supplier>[] = [
    {
      key: 'code',
      header: 'Code',
      // The detail screen's link back returns to this search, filter and page.
      cell: (supplier) => (
        <Link to={`/suppliers/${supplier.id}`} state={{ listSearch: search }}>
          {supplier.code}
        </Link>
      ),
    },
    { key: 'name', header: 'Name', cell: (supplier) => supplier.name },
    { key: 'country', header: 'Country', cell: (supplier) => supplier.hq_country },
    { key: 'factories', header: 'Factories', align: 'right', cell: (supplier) => formatNumber(supplier.factory_count) },
    { key: 'parts', header: 'Parts', align: 'right', cell: (supplier) => formatNumber(supplier.part_count) },
    { key: 'toys', header: 'Toys using', align: 'right', cell: (supplier) => formatNumber(supplier.toy_count) },
    { key: 'status', header: 'Status', cell: (supplier) => <SupplierStatus supplier={supplier} /> },
  ]

  const total = suppliers.data?.total ?? 0
  const emptyMessage =
    total > 0
      ? 'This page is past the last supplier. Use Previous to go back.'
      : q || flagged !== undefined
        ? 'No suppliers match this search and filter.'
        : 'This finisher has no suppliers.'

  return (
    <>
      <PageHeader
        title="Suppliers"
        description="The companies that make this finisher's parts. Open one to flag it or one of its factories."
        actions={
          <>
            <BoolFilter
              label="Status"
              value={flagged}
              onChange={setFilter}
              options={{ all: 'All suppliers', yes: 'Flagged', no: 'Not flagged' }}
            />
            <SearchBox label="Search suppliers" placeholder="Search code or name" value={q} onChange={setQ} />
          </>
        }
      />
      <DataTable
        caption="Suppliers"
        columns={columns}
        rows={suppliers.data?.items}
        rowKey={(supplier) => supplier.id}
        isLoading={suppliers.isPending}
        error={suppliers.error}
        onRetry={() => suppliers.refetch()}
        emptyMessage={emptyMessage}
      />
      <Pagination total={total} limit={PAGE_SIZE} offset={offset} onOffsetChange={setOffset} noun="suppliers" />
    </>
  )
}

/** "Flagged" for a flag on the supplier itself, the number of flagged factories
 *  when it has any, or "Clear" when it has neither. */
export function SupplierStatus({ supplier }: { supplier: Pick<Supplier, 'active_flag' | 'flagged_factory_count'> }) {
  const factories = supplier.flagged_factory_count
  const factoriesText = `${formatNumber(factories)} flagged ${factories === 1 ? 'factory' : 'factories'}`
  if (supplier.active_flag) {
    return (
      <span className="status-with-note">
        <StatusBadge tone="danger">Flagged</StatusBadge>
        {factories > 0 ? <span className="cell-note">{factoriesText}</span> : null}
      </span>
    )
  }
  if (factories > 0) return <StatusBadge tone="danger">{factoriesText}</StatusBadge>
  return <StatusBadge tone="ok">Clear</StatusBadge>
}
