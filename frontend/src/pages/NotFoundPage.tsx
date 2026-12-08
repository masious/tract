import { Link } from 'react-router'

import { PageHeader } from '../components/PageHeader'

export function NotFoundPage() {
  return (
    <>
      <PageHeader title="Page not found" />
      <p className="notice">
        Nothing lives at this address. <Link to="/">Go to the dashboard</Link>
      </p>
    </>
  )
}
