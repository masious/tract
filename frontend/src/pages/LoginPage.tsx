import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Navigate, useNavigate } from 'react-router'

import { api, errorMessage, unwrap } from '../api/client'
import { finishersQuery, meQuery } from '../api/queries'
import { setToken, useToken } from '../auth/session'
import { BrandMark, TraceChain } from '../components/Brand'

export function LoginPage() {
  const token = useToken()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const finishers = useQuery(finishersQuery)
  const [finisherId, setFinisherId] = useState('')

  const login = useMutation({
    mutationFn: (id: string) =>
      unwrap(api.POST('/api/v1/auth/login', { body: { finisher_id: id } })),
    onSuccess: ({ access_token, user, finisher }) => {
      setToken(access_token)
      queryClient.setQueryData(meQuery.queryKey, { user, finisher })
      navigate('/', { replace: true })
    },
  })

  if (token !== null && !login.isPending) return <Navigate to="/" replace />

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (finisherId) login.mutate(finisherId)
  }

  return (
    <div className="login">
      <section className="login__story" aria-label="What FairToy does">
        <div className="login__brand">
          <BrandMark size={32} />
          <span>FairToy</span>
        </div>
        <p className="login__pitch">
          Flag a supplier for child labor and see every toy it reaches, part by part.
        </p>
        <TraceChain />
      </section>

      <main className="login__panel">
        <form className="login__form" onSubmit={onSubmit}>
          <h1>Sign in</h1>

          <div className="field">
            <label htmlFor="finisher">Finisher</label>
            <select
              id="finisher"
              value={finisherId}
              onChange={(event) => setFinisherId(event.target.value)}
              disabled={!finishers.data || login.isPending}
              aria-describedby="finisher-hint"
            >
              <option value="">
                {finishers.isPending ? 'Loading finishers…' : 'Choose a finisher'}
              </option>
              {finishers.data?.map((finisher) => (
                <option key={finisher.id} value={finisher.id}>
                  {finisher.name} ({finisher.code})
                </option>
              ))}
            </select>
            <p id="finisher-hint" className="field__hint">
              No password in this demo. You see only the data of the finisher you pick.
            </p>
          </div>

          {finishers.isError ? (
            <div className="alert" role="alert">
              <p>Could not load the finishers. {errorMessage(finishers.error)}</p>
              <button type="button" className="button" onClick={() => finishers.refetch()}>
                Try again
              </button>
            </div>
          ) : null}

          {login.isError ? (
            <div className="alert" role="alert">
              <p>Could not sign in. {errorMessage(login.error)}</p>
            </div>
          ) : null}

          <button
            type="submit"
            className="button button--primary button--wide"
            disabled={!finisherId || login.isPending}
          >
            {login.isPending ? 'Signing in…' : 'Continue'}
          </button>
        </form>
      </main>
    </div>
  )
}
