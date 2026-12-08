import { Link } from 'react-router'

import type { Schemas } from '../api/client'
import { formatDate, formatNumber } from '../lib/format'
import { StatusBadge } from './StatusBadge'

type TracePath = Schemas['TracePath']

const FLAG_TARGET = { supplier: 'Supplier flagged', factory: 'Factory flagged' } as const

/** Why a toy is affected: one line per flagged source of one of its parts,
 *  read left to right as part → factory → supplier → flag, then whether the
 *  part can be bought from a source no flag reaches. */
export function TracePaths({ paths, id, label }: { paths: TracePath[]; id?: string; label: string }) {
  return (
    <ol className="trace" id={id} aria-label={label}>
      {paths.map((path) => (
        <li key={path.source_id} className="trace__path">
          <ol className="trace__steps">
            <li className="trace__step">
              <span className="trace__kind">Part</span>
              <span className="bom__code">{path.part.code}</span>
              <span>{path.part.name}</span>
              <span className="cell-note">{formatNumber(path.quantity)} per toy</span>
            </li>
            <Arrow />
            <li className="trace__step">
              <span className="trace__kind">Factory</span>
              <span className="bom__code">{path.factory.code}</span>
              <span>{path.factory.name}</span>
            </li>
            <Arrow />
            <li className="trace__step">
              <span className="trace__kind">Supplier</span>
              <Link className="bom__code" to={`/suppliers/${path.supplier.id}`}>
                {path.supplier.code}
              </Link>
              <span>{path.supplier.name}</span>
            </li>
            <Arrow />
            <li className="trace__step trace__step--flag">
              <span className="trace__kind">{path.flags.length === 1 ? 'Flag' : `${path.flags.length} flags`}</span>
              <ul className="trace__flags">
                {path.flags.map((flag) => (
                  <li key={flag.id} className="flag-line">
                    <span className="flag-line__who">
                      {FLAG_TARGET[flag.target]} {formatDate(flag.flagged_at)} by {flag.flagged_by.display_name}:
                    </span>{' '}
                    {flag.reason}
                  </li>
                ))}
              </ul>
            </li>
          </ol>

          {path.alternate_sources.length > 0 ? (
            <div className="trace__alternates">
              <StatusBadge tone="warning">Alternate source available</StatusBadge>
              <ul>
                {path.alternate_sources.map((alternate) => (
                  <li key={alternate.source_id}>
                    <span className="bom__code">{alternate.factory.code}</span> {alternate.factory.name}, supplier{' '}
                    <Link className="bom__code" to={`/suppliers/${alternate.supplier.id}`}>
                      {alternate.supplier.code}
                    </Link>{' '}
                    {alternate.supplier.name}
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p className="trace__alternates cell-note">No alternate source: every source of this part is flagged.</p>
          )}
        </li>
      ))}
    </ol>
  )
}

function Arrow() {
  return (
    <li className="trace__arrow" aria-hidden="true">
      →
    </li>
  )
}
