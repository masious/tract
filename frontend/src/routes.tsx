import type { RouteObject } from 'react-router'

import { RequireAuth } from './auth/RequireAuth'
import { Shell } from './components/Shell'
import { AffectedToysPage } from './pages/AffectedToysPage'
import { DashboardPage } from './pages/DashboardPage'
import { FlagsPage } from './pages/FlagsPage'
import { LoginPage } from './pages/LoginPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { SupplierDetailPage } from './pages/SupplierDetailPage'
import { SuppliersPage } from './pages/SuppliersPage'
import { ToyDetailPage } from './pages/ToyDetailPage'
import { ToysPage } from './pages/ToysPage'

/** The screens in the navigation, in order. */
export const NAV_ITEMS = [
  { to: '/', label: 'Dashboard' },
  { to: '/toys', label: 'Toys' },
  { to: '/suppliers', label: 'Suppliers' },
  { to: '/affected-toys', label: 'Affected toys' },
  { to: '/flags', label: 'Flag history' },
] as const

export const routes: RouteObject[] = [
  { path: '/login', element: <LoginPage /> },
  {
    element: (
      <RequireAuth>
        <Shell />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <DashboardPage /> },
      { path: 'toys', element: <ToysPage /> },
      { path: 'toys/:toyId', element: <ToyDetailPage /> },
      { path: 'suppliers', element: <SuppliersPage /> },
      { path: 'suppliers/:supplierId', element: <SupplierDetailPage /> },
      { path: 'affected-toys', element: <AffectedToysPage /> },
      { path: 'flags', element: <FlagsPage /> },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]
