import { useId } from 'react'

interface BoolFilterProps {
  /** Shown before the control: "Status". */
  label: string
  /** `undefined` shows everything. */
  value: boolean | undefined
  onChange: (value: boolean | undefined) => void
  /** The text of the three choices. */
  options: { all: string; yes: string; no: string }
}

/** A three-way choice for an API filter that takes `true` or `false`. */
export function BoolFilter({ label, value, onChange, options }: BoolFilterProps) {
  const id = useId()
  return (
    <div className="filter">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={value === undefined ? '' : String(value)}
        onChange={(event) => onChange(event.target.value === '' ? undefined : event.target.value === 'true')}
      >
        <option value="">{options.all}</option>
        <option value="true">{options.yes}</option>
        <option value="false">{options.no}</option>
      </select>
    </div>
  )
}
