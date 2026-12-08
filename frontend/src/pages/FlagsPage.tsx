import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import { BoolFilter } from '../components/BoolFilter'
import { DataTable, type Column } from '../components/DataTable'
import { PageHeader } from '../components/PageHeader'
import { Pagination } from '../components/Pagination'
import { SearchBox } from '../components/SearchBox'
import { StatusBadge } from '../components/StatusBadge'
import { formatDate } from '../lib/format'
import { PAGE_SIZE, useListParams } from '../lib/listParams'

type Flag = Schemas['FlagOut']

/** Every flag ever raised, newest first: what was flagged, and who raised and cleared it, when and why. */
export function FlagsPage() {
  const { q, offset, filter: active, setQ, setOffset, setFilter } = useListParams('active')

  const flags = useQuery({
    queryKey: ['flags', 'list', { q, active, offset }],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/flags', {
          params: { query: { q: q || undefined, active, limit: PAGE_SIZE, offset } },
        }),
      ),
  })

  const columns: Column<Flag>[] = [
    { key: 'target', header: 'Flagged', cell: (flag) => <FlagTarget flag={flag} /> },
    {
      key: 'status',
      header: 'Status',
      cell: (flag) =>
        flag.active ? (
          <StatusBadge tone="danger">Active</StatusBadge>
        ) : (
          <StatusBadge tone="neutral">Cleared</StatusBadge>
        ),
    },
    {
      key: 'raised',
      header: 'Raised',
      cell: (flag) => <FlagEvent at={flag.flagged_at} by={flag.flagged_by.display_name} reason={flag.reason} />,
    },
    {
      key: 'cleared',
      header: 'Cleared',
      cell: (flag) =>
        flag.cleared_at ? (
          <FlagEvent at={flag.cleared_at} by={flag.cleared_by?.display_name} reason={flag.cleared_reason} />
        ) : (
          <span className="cell-note">Not cleared</span>
        ),
    },
  ]

  const total = flags.data?.total ?? 0
  const emptyMessage =
    total > 0
      ? 'This page is past the last flag. Use Previous to go back.'
      : q || active !== undefined
        ? 'No flags match this search and filter.'
        : 'No supplier or factory has been flagged yet.'

  return (
    <>
      <PageHeader
        title="Flag history"
        description="Every flag raised on a supplier or a factory, newest first. Cleared flags stay on record."
        actions={
          <>
            <BoolFilter
              label="Status"
              value={active}
              onChange={setFilter}
              options={{ all: 'All flags', yes: 'Active', no: 'Cleared' }}
            />
            <SearchBox label="Search flags" placeholder="Search supplier or factory" value={q} onChange={setQ} />
          </>
        }
      />
      <DataTable
        caption="Flags"
        columns={columns}
        rows={flags.data?.items}
        rowKey={(flag) => flag.id}
        isLoading={flags.isPending}
        error={flags.error}
        onRetry={() => flags.refetch()}
        emptyMessage={emptyMessage}
      />
      <Pagination total={total} limit={PAGE_SIZE} offset={offset} onOffsetChange={setOffset} noun="flags" />
    </>
  )
}

/** What a flag is on: the supplier, or the factory and the supplier that owns it. */
export function FlagTarget({ flag }: { flag: Flag }) {
  const supplier = (
    <Link className="bom__code" to={`/suppliers/${flag.supplier.id}`}>
      {flag.supplier.code}
    </Link>
  )
  if (!flag.factory) {
    return (
      <div className="bom__entity">
        <span className="cell-note">Supplier</span>
        {supplier}
        <span>{flag.supplier.name}</span>
      </div>
    )
  }
  return (
    <div className="bom__entity">
      <span className="cell-note">Factory</span>
      <span className="bom__code">{flag.factory.code}</span>
      <span>{flag.factory.name}</span>
      <span className="cell-note">
        of {supplier} {flag.supplier.name}
      </span>
    </div>
  )
}

/** When, who and why, for raising or clearing a flag. */
export function FlagEvent({ at, by, reason }: { at: string; by?: string | null; reason?: string | null }) {
  return (
    <div className="flag-event">
      <span className="flag-event__who">
        {formatDate(at)}
        {by ? ` by ${by}` : ''}
      </span>
      {reason ? <span>{reason}</span> : null}
    </div>
  )
}
