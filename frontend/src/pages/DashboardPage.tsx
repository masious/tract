import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'

import { api, errorMessage, unwrap, type Schemas } from '../api/client'
import { DataTable, type Column } from '../components/DataTable'
import { PageHeader } from '../components/PageHeader'
import { formatMoney, formatNumber } from '../lib/format'
import { FlagEvent, FlagTarget } from './FlagsPage'
import { ToyStatus } from './ToysPage'

type AffectedToy = Schemas['AffectedToy']
type Flag = Schemas['FlagOut']

const TOP_TOYS = 5
const ACTIVE_FLAGS_SHOWN = 10

/** Home: how much is at risk right now, the toys that carry most of it, and the flags behind it. */
export function DashboardPage() {
  const summary = useQuery({
    queryKey: ['summary'],
    queryFn: () => unwrap(api.GET('/api/v1/summary')),
  })

  const topToys = useQuery({
    queryKey: ['affected-toys', 'top', { limit: TOP_TOYS }],
    queryFn: () =>
      unwrap(api.GET('/api/v1/affected-toys', { params: { query: { sort: 'revenue', limit: TOP_TOYS } } })),
  })

  const activeFlags = useQuery({
    queryKey: ['flags', 'active', { limit: ACTIVE_FLAGS_SHOWN }],
    queryFn: () =>
      unwrap(api.GET('/api/v1/flags', { params: { query: { active: true, limit: ACTIVE_FLAGS_SHOWN } } })),
  })

  const toyColumns: Column<AffectedToy>[] = [
    { key: 'code', header: 'Code', cell: ({ toy }) => <Link to={`/toys/${toy.id}`}>{toy.code}</Link> },
    { key: 'name', header: 'Name', cell: ({ toy }) => toy.name },
    { key: 'units', header: 'Units per year', align: 'right', cell: ({ toy }) => formatNumber(toy.units_per_year) },
    {
      key: 'revenue',
      header: 'Revenue at risk',
      align: 'right',
      cell: ({ toy }) => formatMoney(toy.annual_revenue_usd),
    },
    { key: 'status', header: 'Status', cell: ({ toy }) => <ToyStatus toy={toy} /> },
  ]

  const flagColumns: Column<Flag>[] = [
    { key: 'target', header: 'Flagged', cell: (flag) => <FlagTarget flag={flag} /> },
    {
      key: 'raised',
      header: 'Raised',
      cell: (flag) => <FlagEvent at={flag.flagged_at} by={flag.flagged_by.display_name} reason={flag.reason} />,
    },
  ]

  const data = summary.data
  const flagTotal = activeFlags.data?.total ?? 0

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="What the active flags put at risk across this finisher's toys."
      />

      <section className="section" aria-labelledby="summary-heading">
        <h2 id="summary-heading" className="visually-hidden">
          Summary
        </h2>
        {summary.error ? (
          <div className="alert" role="alert">
            <p>
              <strong>Could not load the summary.</strong> {errorMessage(summary.error)}
            </p>
            <button type="button" className="button" onClick={() => summary.refetch()}>
              Try again
            </button>
          </div>
        ) : data ? (
          <>
            <dl className="tiles" aria-label="Summary figures">
              <Tile label="Toys affected" note={`of ${formatNumber(data.toy_count)} toys`}>
                {formatNumber(data.affected_toy_count)}
              </Tile>
              <Tile label="Revenue at risk" note="per year" wide>
                {formatMoney(data.annual_revenue_at_risk_usd)}
              </Tile>
              <Tile label="Units at risk" note="per year" wide>
                {formatNumber(data.units_per_year_at_risk)}
              </Tile>
              <Tile label="Flagged suppliers" note={`of ${formatNumber(data.supplier_count)} suppliers`}>
                {formatNumber(data.flagged_supplier_count)}
              </Tile>
              <Tile label="Flagged factories" note="with a flag of their own">
                {formatNumber(data.flagged_factory_count)}
              </Tile>
            </dl>
            {data.affected_toy_count === 0 ? (
              <p className="notice">
                Nothing is flagged, so no toy is at risk. Flag a supplier or one of its factories from{' '}
                <Link to="/suppliers">Suppliers</Link> to see what it would affect.
              </p>
            ) : null}
          </>
        ) : (
          <div className="tiles" aria-busy="true">
            <span className="visually-hidden" role="status">
              Loading summary…
            </span>
            {Array.from({ length: 5 }, (_, index) => (
              <div key={index} className="tiles__item" aria-hidden="true">
                <span className="skeleton" />
                <span className="skeleton" />
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="section" aria-labelledby="top-toys-heading">
        <div className="section-header">
          <h2 id="top-toys-heading">Highest revenue at risk</h2>
          <Link to="/affected-toys">All affected toys</Link>
        </div>
        <DataTable
          caption="Affected toys with the highest revenue at risk"
          columns={toyColumns}
          rows={topToys.data?.items}
          rowKey={({ toy }) => toy.id}
          isLoading={topToys.isPending}
          error={topToys.error}
          onRetry={() => topToys.refetch()}
          emptyMessage="No toys are affected."
          skeletonRows={TOP_TOYS}
        />
      </section>

      <section className="section" aria-labelledby="active-flags-heading">
        <div className="section-header">
          <h2 id="active-flags-heading">Active flags</h2>
          <p className="section-header__note">
            {flagTotal > ACTIVE_FLAGS_SHOWN
              ? `The ${ACTIVE_FLAGS_SHOWN} newest of ${formatNumber(flagTotal)}. `
              : null}
            <Link to="/flags">Flag history</Link>
          </p>
        </div>
        <DataTable
          caption="Active flags"
          columns={flagColumns}
          rows={activeFlags.data?.items}
          rowKey={(flag) => flag.id}
          isLoading={activeFlags.isPending}
          error={activeFlags.error}
          onRetry={() => activeFlags.refetch()}
          emptyMessage="No supplier or factory is flagged."
          skeletonRows={3}
        />
      </section>
    </>
  )
}

function Tile({
  label,
  note,
  wide,
  children,
}: {
  label: string
  note: string
  /** For a figure too long for one column. */
  wide?: boolean
  children: React.ReactNode
}) {
  return (
    <div className={wide ? 'tiles__item tiles__item--wide' : 'tiles__item'}>
      <dt>{label}</dt>
      <dd>
        <span className="tiles__value">{children}</span>
        <span className="cell-note">{note}</span>
      </dd>
    </div>
  )
}
