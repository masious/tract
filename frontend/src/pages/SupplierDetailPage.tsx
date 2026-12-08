import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useLocation, useParams } from 'react-router'

import { ApiError, type Schemas } from '../api/client'
import { supplierDetailQuery } from '../api/queries'
import { DataTable, type Column } from '../components/DataTable'
import { FlagDialog, type FlagRequest } from '../components/FlagDialog'
import { PageHeader } from '../components/PageHeader'
import { StatusBadge } from '../components/StatusBadge'
import { formatDate, formatNumber } from '../lib/format'
import { SupplierStatus } from './SuppliersPage'

type Factory = Schemas['SupplierFactory']
type Flag = Schemas['FlagOut']

/** One supplier: its facts, its own flag, and its factories, each of which can be flagged on its own. */
export function SupplierDetailPage() {
  const { supplierId = '' } = useParams()
  const location = useLocation()
  // Set by the link in the Suppliers table, so "All suppliers" returns to the same search, filter and page.
  const listSearch = (location.state as { listSearch?: string } | null)?.listSearch ?? ''
  const back = (
    <Link className="back-link" to={{ pathname: '/suppliers', search: listSearch }}>
      ← All suppliers
    </Link>
  )
  const [dialog, setDialog] = useState<FlagRequest | null>(null)

  const supplier = useQuery(supplierDetailQuery(supplierId))

  // Unknown, another finisher's, or not an id at all: the same answer for each.
  if (supplier.error instanceof ApiError && (supplier.error.status === 404 || supplier.error.status === 422)) {
    return (
      <>
        {back}
        <PageHeader title="Supplier not found" />
        <p className="notice">No supplier of this finisher has this address.</p>
      </>
    )
  }

  const data = supplier.data

  const columns: Column<Factory>[] = [
    { key: 'code', header: 'Code', cell: (factory) => <span className="bom__code">{factory.code}</span> },
    { key: 'name', header: 'Name', cell: (factory) => factory.name },
    {
      key: 'location',
      header: 'Location',
      cell: (factory) => [factory.address_line, factory.city, factory.country].filter(Boolean).join(', '),
    },
    { key: 'parts', header: 'Parts', align: 'right', cell: (factory) => formatNumber(factory.part_count) },
    { key: 'toys', header: 'Toys using', align: 'right', cell: (factory) => formatNumber(factory.toy_count) },
    {
      key: 'status',
      header: 'Status',
      cell: (factory) => <FactoryStatus factory={factory} supplierFlagged={Boolean(data?.active_flag)} />,
    },
    {
      key: 'action',
      header: 'Action',
      cell: (factory) => (
        <button
          type="button"
          className="button button--small"
          aria-label={`${factory.active_flag ? 'Unflag' : 'Flag'} factory ${factory.code}`}
          onClick={() =>
            setDialog({
              action: factory.active_flag ? 'unflag' : 'flag',
              kind: 'factory',
              id: factory.id,
              code: factory.code,
              name: factory.name,
              toyCount: factory.toy_count,
              activeFlag: factory.active_flag,
            })
          }
        >
          {factory.active_flag ? 'Unflag' : 'Flag'}
        </button>
      ),
    },
  ]

  return (
    <>
      {back}
      <PageHeader
        title={data ? data.name : 'Supplier'}
        description={data ? data.code : undefined}
        actions={
          data ? (
            <button
              type="button"
              className={data.active_flag ? 'button' : 'button button--danger'}
              onClick={() =>
                setDialog({
                  action: data.active_flag ? 'unflag' : 'flag',
                  kind: 'supplier',
                  id: data.id,
                  code: data.code,
                  name: data.name,
                  toyCount: data.toy_count,
                  activeFlag: data.active_flag,
                })
              }
            >
              {data.active_flag ? 'Unflag supplier' : 'Flag supplier'}
            </button>
          ) : null
        }
      />

      {data ? (
        <>
          <dl className="facts" aria-label="Supplier facts">
            <Fact label="Status">
              <SupplierStatus supplier={data} />
            </Fact>
            <Fact label="Headquarters">{data.hq_country}</Fact>
            <Fact label="Factories">{formatNumber(data.factory_count)}</Fact>
            <Fact label="Parts">{formatNumber(data.part_count)}</Fact>
            <Fact label="Toys using">{formatNumber(data.toy_count)}</Fact>
          </dl>

          {data.active_flag ? (
            <div className="flag-note" aria-label="Active flag on this supplier">
              <FlagLine flag={data.active_flag} />
              <p className="cell-note">Every part made at any of its factories counts as flagged.</p>
            </div>
          ) : null}

          <p>
            <Link to={{ pathname: '/affected-toys', search: `?supplier_id=${data.id}` }}>
              Affected toys for this supplier
            </Link>
          </p>
        </>
      ) : null}

      <section className="section" aria-labelledby="factories-heading">
        <div className="section-header">
          <h2 id="factories-heading">Factories</h2>
          {data ? (
            <p className="section-header__note">
              A factory flag covers only the parts made at that factory.
            </p>
          ) : null}
        </div>
        <DataTable
          caption="Factories"
          columns={columns}
          rows={data?.factories}
          rowKey={(factory) => factory.id}
          isLoading={supplier.isPending}
          error={supplier.error}
          onRetry={() => supplier.refetch()}
          emptyMessage="This supplier has no factories on record."
          skeletonRows={4}
        />
      </section>

      {dialog ? <FlagDialog request={dialog} onClose={() => setDialog(null)} /> : null}
    </>
  )
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="facts__item">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  )
}

/** "Flagged Dec 8, 2026 by Brightway Toys user: reason". */
function FlagLine({ flag }: { flag: Flag }) {
  return (
    <p className="flag-line">
      <span className="flag-line__who">
        Flagged {formatDate(flag.flagged_at)} by {flag.flagged_by.display_name}:
      </span>{' '}
      {flag.reason}
    </p>
  )
}

/** The factory's own flag with its reason; otherwise whether the supplier's flag covers it. */
function FactoryStatus({ factory, supplierFlagged }: { factory: Factory; supplierFlagged: boolean }) {
  if (factory.active_flag) {
    return (
      <div className="source-flags">
        <StatusBadge tone="danger">Flagged</StatusBadge>
        <FlagLine flag={factory.active_flag} />
      </div>
    )
  }
  if (supplierFlagged) return <StatusBadge tone="neutral">Covered by supplier flag</StatusBadge>
  return <StatusBadge tone="ok">Clear</StatusBadge>
}
