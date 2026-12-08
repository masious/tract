import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '../api/client'
import { DataTable, type Column } from './DataTable'

interface Toy {
  id: string
  code: string
  units: number
}

const columns: Column<Toy>[] = [
  { key: 'code', header: 'Code', cell: (toy) => toy.code },
  { key: 'units', header: 'Units per year', cell: (toy) => toy.units, align: 'right' },
]

const base = { caption: 'Toys', columns, rowKey: (toy: Toy) => toy.id }

describe('DataTable', () => {
  it('shows a loading state before the first response', () => {
    render(<DataTable {...base} rows={undefined} isLoading />)

    expect(screen.getByRole('status')).toHaveTextContent('Loading toys…')
    expect(screen.getByRole('table')).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByRole('table')).toHaveAttribute('data-state', 'loading')
    // The header is already there, so the page does not jump when rows arrive.
    expect(screen.getByRole('columnheader', { name: 'Code' })).toBeInTheDocument()
  })

  it('shows an empty state when the request returned no rows', () => {
    render(<DataTable {...base} rows={[]} isLoading={false} emptyMessage="No toys match this search." />)

    expect(screen.getByText('No toys match this search.')).toBeInTheDocument()
    expect(screen.getByRole('table')).toHaveAttribute('data-state', 'empty')
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows an error state with the reason and a way to retry', async () => {
    const onRetry = vi.fn()
    render(
      <DataTable
        {...base}
        rows={undefined}
        isLoading={false}
        error={new ApiError(500, 'Internal server error')}
        onRetry={onRetry}
      />,
    )

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('Could not load toys. Internal server error')
    expect(screen.getByRole('table')).toHaveAttribute('data-state', 'error')

    await userEvent.click(within(alert).getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalledOnce()
  })

  it('prefers the error over rows left from an earlier response', () => {
    render(
      <DataTable
        {...base}
        rows={[{ id: '1', code: 'TOY-0001', units: 10 }]}
        isLoading={false}
        error={new Error('boom')}
      />,
    )

    expect(screen.getByRole('alert')).toHaveTextContent('Something went wrong. Try again.')
    expect(screen.queryByText('TOY-0001')).not.toBeInTheDocument()
  })

  it('shows the rows once they are loaded', () => {
    render(
      <DataTable
        {...base}
        rows={[
          { id: '1', code: 'TOY-0001', units: 10 },
          { id: '2', code: 'TOY-0002', units: 20 },
        ]}
        isLoading={false}
      />,
    )

    expect(screen.getByRole('table', { name: 'Toys' })).toHaveAttribute('data-state', 'rows')
    expect(screen.getAllByRole('row')).toHaveLength(3)
    expect(screen.getByRole('cell', { name: 'TOY-0002' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: '20' })).toHaveClass('is-right')
  })
})
