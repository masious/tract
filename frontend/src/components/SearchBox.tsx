import { useEffect, useId, useRef, useState } from 'react'

interface SearchBoxProps {
  /** The search currently applied (the `q` sent to the API). */
  value: string
  /** Called with the trimmed text once typing pauses, and at once on clear. */
  onChange: (value: string) => void
  label: string
  placeholder?: string
  delayMs?: number
}

/** The API rejects a `q` longer than this. */
const MAX_LENGTH = 100

/** A search field that reports the text after a short pause in typing. */
export function SearchBox({ value, onChange, label, placeholder, delayMs = 300 }: SearchBoxProps) {
  const id = useId()
  const [text, setText] = useState(value)
  const [lastValue, setLastValue] = useState(value)
  const timer = useRef<number | undefined>(undefined)

  // Follow the applied search when it changes from outside (back button, reset).
  // Text the user is still typing is kept when it already means the same search.
  if (value !== lastValue) {
    setLastValue(value)
    if (value !== text.trim()) setText(value)
  }

  useEffect(() => () => window.clearTimeout(timer.current), [])

  function report(next: string, delay: number) {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      const trimmed = next.trim()
      if (trimmed !== value) onChange(trimmed)
    }, delay)
  }

  return (
    <div className="search" role="search">
      <label htmlFor={id} className="visually-hidden">
        {label}
      </label>
      <input
        id={id}
        type="search"
        value={text}
        maxLength={MAX_LENGTH}
        placeholder={placeholder ?? label}
        autoComplete="off"
        onChange={(event) => {
          setText(event.target.value)
          report(event.target.value, delayMs)
        }}
      />
      {text ? (
        <button
          type="button"
          className="search__clear"
          onClick={() => {
            setText('')
            report('', 0)
          }}
        >
          Clear
        </button>
      ) : null}
    </div>
  )
}
