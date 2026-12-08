import { useId } from 'react'

interface SelectFilterProps {
  /** Shown before the control: "Supplier". */
  label: string
  /** The chosen option's value; `undefined` shows everything. */
  value: string | undefined
  onChange: (value: string | undefined) => void
  /** The text of the choice that filters nothing: "All suppliers". */
  allLabel: string
  options: { value: string; label: string }[]
  disabled?: boolean
}

/** A labelled select for an API filter that takes one id out of a list. */
export function SelectFilter({ label, value, onChange, allLabel, options, disabled }: SelectFilterProps) {
  const id = useId()
  return (
    <div className="filter">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={value ?? ''}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value || undefined)}
      >
        <option value="">{allLabel}</option>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  )
}
