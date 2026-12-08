import { useQuery } from '@tanstack/react-query'
import { Link, useLocation } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import { BoolFilter } from '../components/BoolFilter'
import { DataTable, type Column } from '../components/DataTable'
import { PageHeader } from '../components/PageHeader'
import { Pagination } from '../components/Pagination'
import { SearchBox } from '../components/SearchBox'
import { StatusBadge } from '../components/StatusBadge'
import { formatMoney, formatNumber } from '../lib/format'
import { PAGE_SIZE, useListParams } from '../lib/listParams'

type Toy = Schemas['ToyItem']

/** Every toy of the finisher, with search, the affected filter and paging in the URL. */
export function ToysPage() {
  const { q, offset, filter: affected, setQ, setOffset, setFilter } = useListParams('affected')
  const { search } = useLocation()

  const toys = useQuery({
    queryKey: ['toys', 'list', { q, affected, offset }],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/toys', {
          params: { query: { q: q || undefined, affected, limit: PAGE_SIZE, offset } },
        }),
      ),
  })

  const columns: Column<Toy>[] = [
    {
      key: 'code',
      header: 'Code',
      // The detail screen's link back returns to this search, filter and page.
      cell: (toy) => (
        <Link to={`/toys/${toy.id}`} state={{ listSearch: search }}>
          {toy.code}
        </Link>
      ),
    },
    { key: 'name', header: 'Name', cell: (toy) => toy.name },
    { key: 'price', header: 'Price', align: 'right', cell: (toy) => formatMoney(toy.retail_price_usd) },
    { key: 'units', header: 'Units per year', align: 'right', cell: (toy) => formatNumber(toy.units_per_year) },
    { key: 'parts', header: 'Parts', align: 'right', cell: (toy) => formatNumber(toy.part_count) },
    { key: 'status', header: 'Status', cell: (toy) => <ToyStatus toy={toy} /> },
  ]

  const total = toys.data?.total ?? 0
  const emptyMessage =
    total > 0
      ? 'This page is past the last toy. Use Previous to go back.'
      : q || affected !== undefined
        ? 'No toys match this search and filter.'
        : 'This finisher has no toys.'

  return (
    <>
      <PageHeader
        title="Toys"
        description="Every finished toy and whether a flagged supplier or factory makes one of its parts."
        actions={
          <>
            <BoolFilter
              label="Status"
              value={affected}
              onChange={setFilter}
              options={{ all: 'All toys', yes: 'Affected', no: 'Not affected' }}
            />
            <SearchBox label="Search toys" placeholder="Search code or name" value={q} onChange={setQ} />
          </>
        }
      />
      <DataTable
        caption="Toys"
        columns={columns}
        rows={toys.data?.items}
        rowKey={(toy) => toy.id}
        isLoading={toys.isPending}
        error={toys.error}
        onRetry={() => toys.refetch()}
        emptyMessage={emptyMessage}
      />
      <Pagination total={total} limit={PAGE_SIZE} offset={offset} onOffsetChange={setOffset} noun="toys" />
    </>
  )
}

/** "Affected" with the number of flagged parts, or "Clear". */
export function ToyStatus({ toy }: { toy: Pick<Toy, 'affected' | 'flagged_part_count'> }) {
  if (!toy.affected) return <StatusBadge tone="ok">Clear</StatusBadge>
  return (
    <span className="status-with-note">
      <StatusBadge tone="danger">Affected</StatusBadge>
      <span className="cell-note">
        {formatNumber(toy.flagged_part_count)} flagged {toy.flagged_part_count === 1 ? 'part' : 'parts'}
      </span>
    </span>
  )
}
