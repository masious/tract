import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import { supplierDetailQuery } from '../api/queries'
import { DataTable, type Column } from '../components/DataTable'
import { PageHeader } from '../components/PageHeader'
import { Pagination } from '../components/Pagination'
import { SearchBox } from '../components/SearchBox'
import { SelectFilter } from '../components/SelectFilter'
import { TracePaths } from '../components/TracePaths'
import { formatMoney, formatNumber } from '../lib/format'
import { PAGE_SIZE, useIdParams, useListParams } from '../lib/listParams'

type AffectedToy = Schemas['AffectedToy']

const ID_KEYS = ['supplier_id', 'factory_id'] as const

/** The most suppliers the API returns in one call; enough for the supplier filter. */
const SUPPLIER_OPTIONS_LIMIT = 200

const nameOf = (target: { code: string; name: string }) => `${target.code} · ${target.name}`

/** Every toy an active flag reaches, what is at risk in total, and for each toy
 *  the paths that lead from one of its parts to a flag. */
export function AffectedToysPage() {
  const { q, offset, setQ, setOffset } = useListParams()
  const { ids, setIds } = useIdParams(ID_KEYS)
  const supplierId = ids.supplier_id
  const factoryId = ids.factory_id
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())

  const affected = useQuery({
    queryKey: ['affected-toys', 'list', { q, supplierId, factoryId, offset }],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/affected-toys', {
          params: {
            query: { q: q || undefined, supplier_id: supplierId, factory_id: factoryId, limit: PAGE_SIZE, offset },
          },
        }),
      ),
  })

  const suppliers = useQuery({
    queryKey: ['suppliers', 'list', { limit: SUPPLIER_OPTIONS_LIMIT }],
    queryFn: () =>
      unwrap(api.GET('/api/v1/suppliers', { params: { query: { limit: SUPPLIER_OPTIONS_LIMIT } } })),
  })

  // A link may name a factory alone. Every path left by that filter runs through
  // the factory's supplier, which tells the factory list whose factories to offer.
  const factoriesOf = supplierId ?? (factoryId ? affected.data?.items[0]?.paths[0]?.supplier.id : undefined)
  const supplier = useQuery({ ...supplierDetailQuery(factoriesOf ?? ''), enabled: Boolean(factoriesOf) })

  // An id from the address stays selectable, and so removable, even before its name is known.
  const supplierOptions = (suppliers.data?.items ?? []).map((item) => ({ value: item.id, label: nameOf(item) }))
  if (supplierId && !supplierOptions.some((option) => option.value === supplierId)) {
    supplierOptions.unshift({ value: supplierId, label: 'Selected supplier' })
  }
  const factoryOptions = (supplier.data?.factories ?? []).map((item) => ({ value: item.id, label: nameOf(item) }))
  if (factoryId && !factoryOptions.some((option) => option.value === factoryId)) {
    factoryOptions.unshift({ value: factoryId, label: 'Selected factory' })
  }

  function toggle(toyId: string) {
    setExpanded((current) => {
      const next = new Set(current)
      if (!next.delete(toyId)) next.add(toyId)
      return next
    })
  }

  const columns: Column<AffectedToy>[] = [
    { key: 'code', header: 'Code', cell: ({ toy }) => <Link to={`/toys/${toy.id}`}>{toy.code}</Link> },
    { key: 'name', header: 'Name', cell: ({ toy }) => toy.name },
    { key: 'units', header: 'Units per year', align: 'right', cell: ({ toy }) => formatNumber(toy.units_per_year) },
    {
      key: 'revenue',
      header: 'Revenue at risk',
      align: 'right',
      cell: ({ toy }) => formatMoney(toy.annual_revenue_usd),
    },
    {
      key: 'parts',
      header: 'Flagged parts',
      align: 'right',
      cell: ({ toy }) => formatNumber(toy.flagged_part_count),
    },
    { key: 'paths', header: 'Paths', align: 'right', cell: ({ paths }) => formatNumber(paths.length) },
    {
      key: 'trace',
      header: 'Trace',
      cell: ({ toy }) => {
        const isOpen = expanded.has(toy.id)
        return (
          <button
            type="button"
            className="button button--small"
            aria-expanded={isOpen}
            aria-controls={isOpen ? `trace-${toy.id}` : undefined}
            onClick={() => toggle(toy.id)}
          >
            {isOpen ? 'Hide trace' : 'Show trace'}{' '}
            <span className="visually-hidden">for {toy.code}</span>
          </button>
        )
      },
    },
  ]

  const data = affected.data
  const total = data?.total ?? 0
  const isFiltered = Boolean(q || supplierId || factoryId)
  const emptyMessage =
    total > 0
      ? 'This page is past the last affected toy. Use Previous to go back.'
      : isFiltered
        ? 'No affected toy matches this search and filter.'
        : 'No toys are affected. No supplier or factory that makes their parts is flagged.'

  return (
    <>
      <PageHeader
        title="Affected toys"
        description="Toys with at least one part made by a flagged supplier or factory, and the path from each such part to the flag."
        actions={
          <>
            <SelectFilter
              label="Supplier"
              value={supplierId}
              onChange={(value) => setIds({ supplier_id: value, factory_id: undefined })}
              allLabel="All suppliers"
              options={supplierOptions}
            />
            <SelectFilter
              label="Factory"
              value={factoryId}
              onChange={(value) => setIds({ factory_id: value })}
              allLabel={factoriesOf ? 'All factories' : 'Choose a supplier first'}
              options={factoryOptions}
              disabled={!factoriesOf && !factoryId}
            />
            <SearchBox label="Search affected toys" placeholder="Search code or name" value={q} onChange={setQ} />
          </>
        }
      />

      {data ? (
        <dl className="facts" aria-label="Totals">
          <Total label="Toys affected">{formatNumber(data.totals.toy_count)}</Total>
          <Total label="Units per year at risk">{formatNumber(data.totals.units_per_year)}</Total>
          <Total label="Revenue at risk">{formatMoney(data.totals.annual_revenue_usd)}</Total>
        </dl>
      ) : null}

      {data && (supplierId || factoryId) ? (
        <p className="notice">
          Totals and paths cover only what runs through the chosen {factoryId ? 'factory' : 'supplier'}. Each toy is
          counted once.
        </p>
      ) : null}

      <DataTable
        caption="Affected toys"
        columns={columns}
        rows={data?.items}
        rowKey={({ toy }) => toy.id}
        rowClassName={({ toy }) => (expanded.has(toy.id) ? 'is-expanded' : undefined)}
        expandedRow={({ toy, paths }) =>
          expanded.has(toy.id) ? (
            <TracePaths id={`trace-${toy.id}`} label={`Trace paths for ${toy.code}`} paths={paths} />
          ) : null
        }
        isLoading={affected.isPending}
        error={affected.error}
        onRetry={() => affected.refetch()}
        emptyMessage={emptyMessage}
      />
      <Pagination total={total} limit={PAGE_SIZE} offset={offset} onOffsetChange={setOffset} noun="affected toys" />
    </>
  )
}

function Total({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="facts__item">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  )
}
