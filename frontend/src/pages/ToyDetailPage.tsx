import { useQuery } from '@tanstack/react-query'
import { Link, useLocation, useParams } from 'react-router'

import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { DataTable, type Column } from '../components/DataTable'
import { PageHeader } from '../components/PageHeader'
import { StatusBadge } from '../components/StatusBadge'
import { formatDate, formatMoney, formatNumber } from '../lib/format'
import { ToyStatus } from './ToysPage'

type BomLine = Schemas['BomLineOut']
type Source = Schemas['SourceOut']

/** One row of the BOM table: one source of one part. A part with several
 *  sources spans several rows; only the first shows the part and quantity. */
interface BomRow {
  line: BomLine
  /** `null` only for a part that has no source at all. */
  source: Source | null
  isFirstOfPart: boolean
}

function bomRows(bom: BomLine[]): BomRow[] {
  return bom.flatMap((line): BomRow[] =>
    line.sources.length === 0
      ? [{ line, source: null, isFirstOfPart: true }]
      : line.sources.map((source, index) => ({ line, source, isFirstOfPart: index === 0 })),
  )
}

const FLAG_TARGET = { supplier: 'Supplier flagged', factory: 'Factory flagged' } as const

/** One toy: its facts, then every part with every source of that part. */
export function ToyDetailPage() {
  const { toyId = '' } = useParams()
  const location = useLocation()
  // Set by the link in the Toys table, so "All toys" returns to the same search, filter and page.
  const listSearch = (location.state as { listSearch?: string } | null)?.listSearch ?? ''
  const back = (
    <Link className="back-link" to={{ pathname: '/toys', search: listSearch }}>
      ← All toys
    </Link>
  )

  const toy = useQuery({
    queryKey: ['toys', 'detail', toyId],
    queryFn: () => unwrap(api.GET('/api/v1/toys/{toy_id}', { params: { path: { toy_id: toyId } } })),
  })

  // Unknown, another finisher's, or not an id at all: the same answer for each.
  if (toy.error instanceof ApiError && (toy.error.status === 404 || toy.error.status === 422)) {
    return (
      <>
        {back}
        <PageHeader title="Toy not found" />
        <p className="notice">No toy of this finisher has this address.</p>
      </>
    )
  }

  const data = toy.data
  const flaggedSources = data ? data.bom.reduce((n, line) => n + line.sources.filter(isHit).length, 0) : 0

  const columns: Column<BomRow>[] = [
    {
      key: 'part',
      header: 'Part',
      cell: ({ line, isFirstOfPart }) => (
        // Repeated for screen readers on the part's other rows, where it is not drawn.
        <div className={isFirstOfPart ? 'bom__part' : 'visually-hidden'}>
          <span className="bom__code">{line.part.code}</span>
          <span>{line.part.name}</span>
          {isFirstOfPart && line.has_clean_alternate ? (
            <StatusBadge tone="warning">Alternate source available</StatusBadge>
          ) : null}
        </div>
      ),
    },
    {
      key: 'quantity',
      header: 'Quantity',
      align: 'right',
      cell: ({ line, isFirstOfPart }) => (
        <span className={isFirstOfPart ? undefined : 'visually-hidden'}>{formatNumber(line.quantity)}</span>
      ),
    },
    {
      key: 'factory',
      header: 'Factory',
      cell: ({ source }) =>
        source ? (
          <div className="bom__entity">
            <span className="bom__code">{source.factory.code}</span>
            <span>{source.factory.name}</span>
            <span className="cell-note">
              {[source.factory.city, source.factory.country].filter(Boolean).join(', ')}
            </span>
          </div>
        ) : (
          <span className="cell-note">No source on record</span>
        ),
    },
    {
      key: 'supplier',
      header: 'Supplier',
      cell: ({ source }) =>
        source ? (
          <div className="bom__entity">
            <Link className="bom__code" to={`/suppliers/${source.supplier.id}`}>
              {source.supplier.code}
            </Link>
            <span>{source.supplier.name}</span>
          </div>
        ) : null,
    },
    {
      key: 'unit-cost',
      header: 'Unit cost',
      align: 'right',
      cell: ({ source }) => (source ? formatMoney(source.unit_cost_usd) : null),
    },
    {
      key: 'status',
      header: 'Source status',
      cell: ({ source }) => (source ? <SourceStatus source={source} /> : null),
    },
  ]

  return (
    <>
      {back}
      <PageHeader title={data ? data.name : 'Toy'} description={data ? data.code : undefined} />

      {data ? (
        <dl className="facts" aria-label="Toy facts">
          <Fact label="Status">
            <ToyStatus toy={data} />
          </Fact>
          <Fact label="Retail price">{formatMoney(data.retail_price_usd)}</Fact>
          <Fact label="Units per year">{formatNumber(data.units_per_year)}</Fact>
          <Fact label="Annual revenue">{formatMoney(data.annual_revenue_usd)}</Fact>
          <Fact label="Parts">{formatNumber(data.part_count)}</Fact>
        </dl>
      ) : null}

      <section className="bom" aria-labelledby="bom-heading">
        <div className="section-header">
          <h2 id="bom-heading">Bill of materials</h2>
          {data ? (
            <p className="section-header__note">
              {data.affected
                ? `${formatNumber(flaggedSources)} flagged ${flaggedSources === 1 ? 'source' : 'sources'} across ${formatNumber(data.flagged_part_count)} ${data.flagged_part_count === 1 ? 'part' : 'parts'}.`
                : 'No source of any part is flagged.'}
            </p>
          ) : null}
        </div>
        <DataTable
          caption="Bill of materials"
          columns={columns}
          rows={data ? bomRows(data.bom) : undefined}
          rowKey={({ line, source }) => `${line.part.id}:${source?.id ?? 'none'}`}
          rowClassName={({ source, isFirstOfPart }) =>
            [isFirstOfPart ? 'is-part-start' : 'is-part-continued', source && isHit(source) ? 'is-flagged' : '']
              .filter(Boolean)
              .join(' ')
          }
          isLoading={toy.isPending}
          error={toy.error}
          onRetry={() => toy.refetch()}
          emptyMessage="This toy has no parts on record."
          skeletonRows={8}
        />
      </section>
    </>
  )
}

function isHit(source: Source): boolean {
  return source.flags.length > 0
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="facts__item">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  )
}

/** "Clear", or "Flagged" with the reason of each active flag that hits the source. */
function SourceStatus({ source }: { source: Source }) {
  if (!isHit(source)) return <StatusBadge tone="ok">Clear</StatusBadge>
  return (
    <div className="source-flags">
      <StatusBadge tone="danger">Flagged</StatusBadge>
      <ul>
        {source.flags.map((flag) => (
          <li key={flag.id}>
            <span className="source-flags__target">
              {FLAG_TARGET[flag.target]}, {formatDate(flag.flagged_at)}:
            </span>{' '}
            {flag.reason}
          </li>
        ))}
      </ul>
    </div>
  )
}
