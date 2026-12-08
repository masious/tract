import { useQuery } from '@tanstack/react-query'
import { NavLink, Outlet } from 'react-router'

import { errorMessage } from '../api/client'
import { meQuery } from '../api/queries'
import { clearToken } from '../auth/session'
import { NAV_ITEMS } from '../routes'
import { BrandMark } from './Brand'

/** The frame around every signed-in screen: who you are, where you can go, Sign out. */
export function Shell() {
  const me = useQuery(meQuery)

  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="shell__side">
        <div className="shell__brand">
          <BrandMark />
          <span>FairToy</span>
        </div>

        <div className="shell__tenant" aria-live="polite">
          {me.data ? (
            <>
              <p className="shell__finisher" data-testid="finisher-name">
                {me.data.finisher.name}
              </p>
              <p className="shell__finisher-code">{me.data.finisher.code}</p>
            </>
          ) : me.isError ? (
            <>
              <p className="shell__tenant-error">{errorMessage(me.error)}</p>
              <button type="button" className="button button--on-dark" onClick={() => me.refetch()}>
                Try again
              </button>
            </>
          ) : (
            <p className="shell__tenant-loading">Loading your account…</p>
          )}
        </div>

        <nav className="shell__nav" aria-label="Main">
          <ul>
            {NAV_ITEMS.map((item) => (
              <li key={item.to}>
                <NavLink to={item.to} end={item.to === '/'}>
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>

        <div className="shell__account">
          {me.data ? <p className="shell__user">{me.data.user.display_name}</p> : null}
          <button type="button" className="button button--on-dark" onClick={clearToken}>
            Sign out
          </button>
        </div>
      </aside>

      <main id="main" className="shell__main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  )
}
