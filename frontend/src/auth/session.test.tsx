// The sign-in journey of phase 9, through the real app and a stubbed API.
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { FIN_001, FIN_004, UNAUTHENTICATED, json, meOf, renderApp, stubApi } from '../test/helpers'
import { getToken, setToken } from './session'

const finishers = () => json(200, [FIN_001, FIN_004])

describe('signing in', () => {
  it('sends a visitor without a token to the login screen', async () => {
    const fetchMock = stubApi({ 'GET /api/v1/auth/finishers': finishers })
    const { router } = renderApp('/toys')

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/login')
    // No protected call was attempted.
    expect(fetchMock.mock.calls.map(([request]) => new URL((request as Request).url).pathname)).toEqual([
      '/api/v1/auth/finishers',
    ])
  })

  it('picks a finisher, lands in the shell with its name, and signs out', async () => {
    const user = userEvent.setup()
    const fetchMock = stubApi({
      'GET /api/v1/auth/finishers': finishers,
      'POST /api/v1/auth/login': async (request) => {
        const body = await request.json()
        expect(body).toEqual({ finisher_id: FIN_004.id })
        return json(200, { access_token: 'token-004', token_type: 'bearer', ...meOf(FIN_004) })
      },
    })
    const { router } = renderApp('/login')

    const continueButton = screen.getByRole('button', { name: 'Continue' })
    expect(continueButton).toBeDisabled()

    await user.selectOptions(
      await screen.findByRole('combobox', { name: 'Finisher' }),
      await screen.findByRole('option', { name: 'Maple & Finch (FIN-004)' }),
    )
    await user.click(continueButton)

    expect(await screen.findByTestId('finisher-name')).toHaveTextContent('Maple & Finch')
    expect(router.state.location.pathname).toBe('/')
    expect(getToken()).toBe('token-004')
    expect(screen.getByRole('navigation', { name: 'Main' })).toBeInTheDocument()
    // The login response already named the finisher: no extra /me call.
    const called = fetchMock.mock.calls.map(([request]) => new URL((request as Request).url).pathname)
    expect(called.slice(0, 2)).toEqual(['/api/v1/auth/finishers', '/api/v1/auth/login'])
    expect(called).not.toContain('/api/v1/me')

    await user.click(screen.getByRole('button', { name: 'Sign out' }))

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/login')
    expect(getToken()).toBeNull()
  })

  it('stays signed in after a reload, sending the stored token', async () => {
    setToken('token-001')
    const fetchMock = stubApi({ 'GET /api/v1/me': () => json(200, meOf(FIN_001)) })
    const { router } = renderApp('/suppliers')

    expect(await screen.findByTestId('finisher-name')).toHaveTextContent('Brightway Toys')
    expect(router.state.location.pathname).toBe('/suppliers')
    expect(screen.getByRole('link', { name: 'Suppliers' })).toHaveAttribute('aria-current', 'page')
    const request = fetchMock.mock.calls[0]![0] as Request
    expect(request.headers.get('Authorization')).toBe('Bearer token-001')
  })

  it('reports a failed sign-in and stays on the login screen', async () => {
    const user = userEvent.setup()
    stubApi({
      'GET /api/v1/auth/finishers': finishers,
      'POST /api/v1/auth/login': () => json(404, { detail: 'Finisher not found' }),
    })
    renderApp('/login')

    await user.selectOptions(
      await screen.findByRole('combobox', { name: 'Finisher' }),
      await screen.findByRole('option', { name: 'Brightway Toys (FIN-001)' }),
    )
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not sign in. Finisher not found')
    expect(getToken()).toBeNull()
  })
})

describe('a 401 from the API', () => {
  it('clears the token and returns the user to the login screen', async () => {
    setToken('expired-token')
    stubApi({ 'GET /api/v1/me': UNAUTHENTICATED, 'GET /api/v1/auth/finishers': finishers })
    const { router } = renderApp('/toys')

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/login')
    expect(getToken()).toBeNull()
  })

  it('drops everything fetched for the session that ended', async () => {
    setToken('token-001')
    let authorized = true
    stubApi({
      'GET /api/v1/me': () => (authorized ? json(200, meOf(FIN_001)) : UNAUTHENTICATED()),
      'GET /api/v1/auth/finishers': finishers,
    })
    const { queryClient } = renderApp('/')
    expect(await screen.findByTestId('finisher-name')).toHaveTextContent('Brightway Toys')

    // The token expires; the next call to the API is refused.
    authorized = false
    await queryClient.refetchQueries({ queryKey: ['me'] }).catch(() => {})

    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    await waitFor(() => expect(queryClient.getQueryData(['me'])).toBeUndefined())
    expect(getToken()).toBeNull()
  })
})
