import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Pagination } from './Pagination'
import { SearchBox } from './SearchBox'
import { StatusBadge } from './StatusBadge'

describe('Pagination', () => {
  it('names the range and moves by one page', async () => {
    const onOffsetChange = vi.fn()
    render(<Pagination total={305} limit={50} offset={50} noun="toys" onOffsetChange={onOffsetChange} />)

    expect(screen.getByRole('status')).toHaveTextContent('51–100 of 305 toys')

    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(onOffsetChange).toHaveBeenLastCalledWith(100)
    await userEvent.click(screen.getByRole('button', { name: 'Previous' }))
    expect(onOffsetChange).toHaveBeenLastCalledWith(0)
  })

  it('disables Previous on the first page and Next on the last', () => {
    const { rerender } = render(<Pagination total={120} limit={50} offset={0} onOffsetChange={() => {}} />)
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled()

    rerender(<Pagination total={120} limit={50} offset={100} onOffsetChange={() => {}} />)
    expect(screen.getByRole('status')).toHaveTextContent('101–120 of 120 rows')
    expect(screen.getByRole('button', { name: 'Previous' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
  })

  it('renders nothing for an empty result', () => {
    const { container } = render(<Pagination total={0} limit={50} offset={0} onOffsetChange={() => {}} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('SearchBox', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('reports the trimmed text once, after typing pauses', () => {
    vi.useFakeTimers()
    const onChange = vi.fn()
    render(<SearchBox value="" onChange={onChange} label="Search toys" />)
    const input = screen.getByRole('searchbox', { name: 'Search toys' })

    fireEvent.change(input, { target: { value: 'com' } })
    fireEvent.change(input, { target: { value: ' comet ' } })
    expect(onChange).not.toHaveBeenCalled()

    act(() => {
      vi.advanceTimersByTime(300)
    })
    expect(onChange).toHaveBeenCalledExactlyOnceWith('comet')
  })

  it('clears at once', async () => {
    const onChange = vi.fn()
    render(<SearchBox value="comet" onChange={onChange} label="Search toys" delayMs={0} />)

    await userEvent.click(screen.getByRole('button', { name: 'Clear' }))

    expect(screen.getByRole('searchbox')).toHaveValue('')
    await vi.waitFor(() => expect(onChange).toHaveBeenCalledExactlyOnceWith(''))
  })

  it('follows a search applied from outside', () => {
    const { rerender } = render(<SearchBox value="comet" onChange={() => {}} label="Search toys" />)
    rerender(<SearchBox value="" onChange={() => {}} label="Search toys" />)
    expect(screen.getByRole('searchbox')).toHaveValue('')
  })
})

describe('StatusBadge', () => {
  it.each(['danger', 'ok', 'warning', 'neutral'] as const)(
    'pairs the %s color with text and an icon',
    (tone) => {
      const { container } = render(<StatusBadge tone={tone}>Affected</StatusBadge>)

      expect(screen.getByText('Affected')).toBeVisible()
      expect(container.querySelector('svg[aria-hidden="true"] path')).not.toBeNull()
    },
  )
})
