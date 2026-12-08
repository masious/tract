# Frontend guide

How the React app in `frontend/` is put together, and the shared pieces every screen must use. What each screen shows is in [spec.md](spec.md), "UI". Commands and setup are in [development.md](development.md).

## Structure

```
frontend/
  scripts/gen-api.mjs     Regenerates the API types from the backend
  src/
    main.tsx              Entry: fonts, styles, browser router
    App.tsx               Providers; drops cached data when the session ends
    routes.tsx            Every route, and NAV_ITEMS for the navigation
    api/
      schema.d.ts         Generated from the OpenAPI document. Never edit by hand.
      client.ts           `api`, `unwrap`, `ApiError`, `errorMessage`
      queryClient.ts      TanStack Query defaults
      queries.ts          Queries used by more than one screen (`meQuery`, `finishersQuery`, `supplierDetailQuery`), and `invalidateFlagDependent`
    auth/
      session.ts          The token in sessionStorage
      RequireAuth.tsx     Route guard
    components/           Shell and the shared pieces listed below
    lib/
      listParams.ts       `useListParams` and `useIdParams`: search, filters and page kept in the URL
      format.ts           `formatMoney`, `formatNumber`, `formatDate`
    pages/                One file per screen
    styles/
      tokens.css          Design tokens
      app.css             All styles, written against the tokens
    test/                 Test setup and helpers
```

## Calling the API

There is one client, `api` in `src/api/client.ts`, typed from the backend's OpenAPI document. Do not call `fetch` anywhere else.

```ts
import { useQuery } from '@tanstack/react-query'
import { api, unwrap } from '../api/client'

const toys = useQuery({
  queryKey: ['toys', { q, offset }],
  queryFn: () => unwrap(api.GET('/api/v1/toys', { params: { query: { q, offset } } })),
})
```

- `api` adds `Authorization: Bearer <token>` to every call when a token exists.
- `unwrap` returns the response body, or throws an `ApiError` carrying the HTTP `status` and the API's `detail` string. `status` is `0` when the server could not be reached.
- `errorMessage(error)` gives the text to show a user.
- Types for request and response bodies come from `Schemas` (`Schemas['FinisherOut']`), also exported by `client.ts`.
- Queries retry once after a `5xx` or a network failure and never after a `4xx`. Data is fresh for 30 seconds.
- Query keys start with the resource, then `'list'` or `'detail'`: `['toys', 'list', {q, affected, offset}]`, `['toys', 'detail', toyId]`, and the same under `'suppliers'`.
- A flag or unflag changes what many screens show. `invalidateFlagDependent(queryClient)` in `src/api/queries.ts` invalidates every key in `FLAG_DEPENDENT_KEYS` by its first element: `['toys']`, `['suppliers']`, `['affected-toys']`, `['flags']`, `['summary']`. Queries on screen refetch at once; the rest refetch when their screen is next opened. A new screen whose data depends on flags must start its query key with one of those, or add its key to the list.
- The other keys in use: `['affected-toys', 'list', {q, supplierId, factoryId, offset}]` and `['affected-toys', 'top', {limit}]` (dashboard); `['flags', 'list', {q, active, offset}]` and `['flags', 'active', {limit}]` (dashboard); `['summary']`; `['suppliers', 'list', {limit: 200}]` for the supplier filter on Affected toys.

### Regenerating the types

Run `npm run gen:api` in `frontend/` whenever an endpoint or a response model changes in the backend, and commit `src/api/schema.d.ts`. The script imports the FastAPI app to build the document, so it needs `uv` but not a running API or database.

## Session

- The token is the only thing stored, under `fairtoy.token` in `sessionStorage`. It survives a reload and ends with the tab.
- The finisher and user shown in the shell come from `GET /me` (`meQuery`). The login screen fills that query from the login response, so signing in costs no extra call.
- A `401` from any call clears the token. `RequireAuth` wraps every route except `/login` and renders the login screen as soon as no token exists, so the user is returned there without any screen handling the `401` itself.
- When the token is cleared, by Sign out or by a `401`, `App` empties the whole query cache. Nothing fetched for one finisher is still in memory when the next one signs in (AC25).
- To sign out from code, call `clearToken()`.

## Routes

| Path | Screen | State |
|---|---|---|
| `/login` | Login | built |
| `/` | Dashboard | built |
| `/toys`, `/toys/:toyId` | Toys, Toy detail | built |
| `/suppliers`, `/suppliers/:supplierId` | Suppliers, Supplier detail | built |
| `/affected-toys` | Affected toys. Reads `supplier_id` and `factory_id` from the query string. | built |
| `/flags` | Flag history | built |
| anything else | Page not found | built |

To add a screen, write it in `src/pages/` and add its route in `src/routes.tsx`. The navigation is `NAV_ITEMS` in the same file.

## Shared components

Use these on every screen instead of writing new ones. All are in `src/components/`.

| Component | Use it for | Notes |
|---|---|---|
| `PageHeader` | The title row of a screen | `title`, optional `description`, optional `actions` (search box, filters, buttons) at the right. |
| `DataTable` | Every table | Shows exactly one of four states: loading, error, empty, rows. Pass `rows` (leave `undefined` until the first response), `isLoading`, `error` and `onRetry` straight from the query. `caption` names the table for screen readers and is used in the loading and error text. A column is `{key, header, cell, align}`; use `align: 'right'` for numbers and money. An error wins over rows left from an earlier response. Optional `rowClassName(row)` puts a class on a row's `<tr>`, for example to highlight it. Optional `expandedRow(row)` returns content drawn in a full-width row under that row, or `null` for none; the screen keeps which rows are open and puts the toggle button in a column, with `aria-expanded`. |
| `Pagination` | Under a paged table | Takes `total`, `limit`, `offset` from the list envelope and calls `onOffsetChange`. `noun` is the plural shown in "51–100 of 305 toys". Renders nothing when `total` is 0. |
| `SearchBox` | The `q` filter | Calls `onChange` with the trimmed text 300 ms after typing stops, and immediately on Clear. Limits input to the API's 100 characters. Pass `setQ` from `useListParams`, which also returns to the first page. |
| `BoolFilter` | A `true`/`false` API filter (`affected`, `flagged`) | A labelled select with three choices. `value` is `true`, `false` or `undefined` for everything; `options` gives the three texts as `{all, yes, no}`. |
| `SelectFilter` | An API filter that takes one id out of a list (`supplier_id`, `factory_id`) | A labelled select. `value` is the chosen id or `undefined`; `allLabel` is the text of the choice that filters nothing; `options` are `{value, label}`. |
| `TracePaths` | The trace paths of an affected toy | `paths` from `/affected-toys`, and a `label` for the list. See "The three flag screens" below. |
| `StatusBadge` | Any status | `tone` is `danger`, `ok`, `warning` or `neutral`. The text is required and every tone has its own icon, so a status never depends on color alone. Suggested use: `danger` for affected or flagged, `ok` for clear, `warning` for "alternate source available". |
| `FlagDialog` | Flagging or unflagging a supplier or a factory | The only place the four write endpoints are called. See "The flag dialog" below. |
| `BrandMark`, `TraceChain` | The logo; the four-block trace drawing on the login screen | Decorative. |

A list screen is these pieces together. `src/pages/ToysPage.tsx` is the model to copy (`SuppliersPage.tsx` is the same with `'flagged'`):

```tsx
const { q, offset, filter: affected, setQ, setOffset, setFilter } = useListParams('affected')
const toys = useQuery({
  queryKey: ['toys', 'list', { q, affected, offset }],
  queryFn: () => unwrap(api.GET('/api/v1/toys', {
    params: { query: { q: q || undefined, affected, limit: PAGE_SIZE, offset } },
  })),
})

<PageHeader title="Toys" actions={<>
  <BoolFilter label="Status" value={affected} onChange={setFilter}
              options={{ all: 'All toys', yes: 'Affected', no: 'Not affected' }} />
  <SearchBox label="Search toys" value={q} onChange={setQ} />
</>} />
<DataTable caption="Toys" columns={columns} rows={toys.data?.items} rowKey={(toy) => toy.id}
           isLoading={toys.isPending} error={toys.error} onRetry={() => toys.refetch()}
           emptyMessage="No toys match this search and filter." />
<Pagination total={toys.data?.total ?? 0} limit={PAGE_SIZE} offset={offset} onOffsetChange={setOffset} noun="toys" />
```

### List state in the URL

`useListParams(filterKey)` in `src/lib/listParams.ts` is the only place a list screen keeps its search, filter and page. They live in the query string (`/toys?q=comet&affected=true&offset=50`), so they survive a reload, follow the back and forward buttons, and can be sent as a link. Do not copy them into component state.

- It returns `q`, `offset`, `filter` and the setters `setQ`, `setOffset`, `setFilter`. `filterKey` names the yes/no parameter: `'affected'` for toys, `'flagged'` for suppliers.
- Defaults are left out of the URL: no `q`, no filter, `offset` 0.
- Changing the search or the filter returns to the first page.
- A new page or filter adds a history entry, so Back undoes it. Search text replaces the current entry, so Back does not step through half-typed words.
- A value that makes no sense (`affected=maybe`, `offset=-7`) is read as absent; an `offset` between pages is rounded down to a page start.
- `PAGE_SIZE` (50) is the `limit` every list screen sends.
- A screen with no yes/no filter calls `useListParams()` with no argument.
- `useIdParams(['supplier_id', 'factory_id'])`, in the same file, keeps id filters in the URL beside them. It returns `ids` and `setIds({...})`, which changes several at once, returns to the first page and adds a history entry. A value that is not a UUID is read as absent, because the API would answer `422`.

A link from a list row to a detail screen passes the list's query string in the link state (`state={{ listSearch }}`), and the detail screen's "All toys" or "All suppliers" link uses it to return to the same search, filter and page. Opened directly, the detail screen links to the plain list.

### Numbers, money and dates

Use `src/lib/format.ts` everywhere a value is shown: `formatNumber(860078)` gives `860,078`; `formatMoney('10553157.06')` takes the API's decimal string and gives `$10,553,157.06`; `formatDate(iso)` gives the UTC day as `Dec 8, 2026`.

### Showing what is flagged

- A toy: `ToyStatus` (exported from `src/pages/ToysPage.tsx`) shows a `danger` badge "Affected" with the number of flagged parts, or an `ok` badge "Clear".
- The bill of materials on Toy detail has one row per source. A part with several sources spans several rows; the part and quantity are drawn on the first and repeated as hidden text on the rest, so every row reads whole to a screen reader. A source hit by a flag gets the row class `is-flagged` (tinted, with a bar at its left edge), a `danger` badge "Flagged", and under it each flag as "Supplier flagged" or "Factory flagged", the date and the reason. A part with `has_clean_alternate` carries a `warning` badge "Alternate source available".

- A supplier: `SupplierStatus` (exported from `src/pages/SuppliersPage.tsx`) shows a `danger` badge "Flagged" for a flag on the supplier itself, with the number of flagged factories beside it when there are any; a `danger` badge "1 flagged factory" when only factories are flagged; otherwise an `ok` badge "Clear".
- Supplier detail shows the supplier's own active flag in a `flag-note` block as "Flagged Dec 8, 2026 by (user): (reason)". In its factories table a factory with its own flag shows a `danger` badge "Flagged" and the same line; a factory with none, under a flagged supplier, shows a `neutral` badge "Covered by supplier flag", because its parts count as flagged all the same (D3).
- The supplier in a toy's bill of materials links to that supplier's detail screen.

### The three flag screens

Affected toys (`src/pages/AffectedToysPage.tsx`)

- The totals bar is a `dl` labelled "Totals" with toys affected, units per year at risk and revenue at risk, from `totals` in the response. With a supplier or factory chosen, a line under it says the totals and paths cover only what runs through it.
- One table row per toy. The last column holds a button, "Show trace" or "Hide trace" (its accessible name ends "for TOY-0032"), that opens the toy's paths in a row under it, through `DataTable`'s `expandedRow`. Several toys can be open at once; which are open is component state, not in the URL.
- `TracePaths` draws each path as one line of four steps in this order, with an arrow between them: Part (code, name, quantity per toy), Factory, Supplier (a link to Supplier detail), Flag. The flag step lists each flag that hits the source as "Supplier flagged" or "Factory flagged", the date, who and the reason; with two it is headed "2 flags". Under the steps, a `warning` badge "Alternate source available" with each alternate's factory and supplier, or the sentence "No alternate source: every source of this part is flagged."
- Filters: a Supplier select filled by one `/suppliers` call with `limit=200`, and a Factory select filled from that supplier's detail, so it is disabled until a supplier is chosen. Choosing another supplier drops the factory. A link that carries `factory_id` alone works too: the factories offered are those of the supplier on the paths returned. An id from the address that is not in a list yet shows as "Selected supplier" or "Selected factory", so it can always be removed.

Flag history (`src/pages/FlagsPage.tsx`)

- Columns: what was flagged (`FlagTarget`: "Supplier" or "Factory", its code and name, and for a factory its supplier), a `danger` badge "Active" or a `neutral` badge "Cleared", then Raised and Cleared, each drawn by `FlagEvent` as the date and user over the reason. A flag still active reads "Not cleared".
- The Status filter is the API's `active` and the search its `q`; both are in the URL through `useListParams('active')`.
- There is no Unflag button here; a flag is cleared from Supplier detail.

Dashboard (`src/pages/DashboardPage.tsx`)

- Five tiles in a `dl` labelled "Summary figures", from `/summary`: toys affected (of all toys), revenue at risk, units at risk, flagged suppliers (of all suppliers), flagged factories. The tiles are not a table, so they have their own loading skeleton and their own error alert with "Try again". With nothing affected, a line under them says so and links to Suppliers.
- "Highest revenue at risk": `/affected-toys?sort=revenue&limit=5`, with a link to Affected toys.
- "Active flags": the 10 newest from `/flags?active=true&limit=10`, using `FlagTarget` and `FlagEvent`, with a link to Flag history. When there are more than 10 the heading row says "The 10 newest of 14."
- The three parts load and fail independently.

### The flag dialog

`FlagDialog` in `src/components/FlagDialog.tsx` is the one dialog for all four actions. A screen keeps a `FlagRequest | null` in state and renders the dialog while it is set:

```tsx
const [dialog, setDialog] = useState<FlagRequest | null>(null)

<button onClick={() => setDialog({ action: 'flag', kind: 'supplier', id, code, name, toyCount: supplier.toy_count })}>
  Flag supplier
</button>
{dialog ? <FlagDialog request={dialog} onClose={() => setDialog(null)} /> : null}
```

- `action` is `flag` or `unflag`, `kind` is `supplier` or `factory`. Choose `action` from the target's `active_flag` when the button is pressed. For an unflag, pass that flag as `activeFlag` and the dialog shows what is being cleared.
- The title names the target ("Flag supplier SUP-001"), the body gives its name and how many toys use it (`toyCount`, the API's `toy_count`).
- The confirm button is disabled until the reason has a character that is not white space. The reason is sent trimmed and the field stops at the API's 1000 characters.
- On success the dialog calls `invalidateFlagDependent`, waits for the screen behind it to refetch, and only then closes, so the user never sees the old state. The screen does nothing itself.
- On failure it stays open with the reason kept and shows the server's `detail` in an alert; confirming again retries.
- Cancel, Escape and a click outside close it without sending, except while a call is in flight. Focus starts in the reason, Tab stays inside the dialog, and focus returns to the button that opened it.
- It is built from a `div` with `role="dialog"`, not the `<dialog>` element, whose `showModal` jsdom does not implement.

## Design tokens

Every color, font size, space and radius is a custom property in `src/styles/tokens.css`. `app.css` uses only those. To change the look, change a token; to need a new value, add a token and list it here.

| Group | Tokens | Use |
|---|---|---|
| Surfaces and text | `--paper` `#eef2f6`, `--surface` `#ffffff`, `--ink` `#131b2b`, `--ink-muted` `#56627a`, `--line` `#d3dae4`, `--line-strong` `#aab5c6`, `--scrim` (`--ink` at 60%) | Page background, tables and inputs, text, secondary text, borders, the layer behind a dialog |
| Side panel | `--navy` `#152042`, `--navy-raised` `#22305c`, `--on-navy` `#ffffff`, `--on-navy-muted` `#c3cde8` | Shell side panel and the left half of the login screen |
| Action | `--action` `#2348c7`, `--action-hover` `#1a389f`, `--focus` `#f2b81c` | Primary buttons and links; the keyboard focus ring |
| Status | `--danger` `#b3192a`, `--ok` `#17693f`, `--warning` `#8a4d00`, `--neutral` `#4a556b`, each with a `-tint` background | Badges, alerts, table error text |
| Toy blocks | `--block-blue` `#3b6cf0`, `--block-red` `#e03a3e`, `--block-yellow` `#f2b81c` | The mark, the trace drawing, the current navigation item. Not for status. |
| Type | `--font-display` (Bricolage Grotesque), `--font-body` (Atkinson Hyperlegible Next); sizes `--text-sm` 0.875rem, `--text-md` 1rem, `--text-lg` 1.25rem, `--text-xl` 1.75rem, `--text-2xl` 2.5rem | Headings and the finisher name use the display face; everything else the body face |
| Space | `--space-1` to `--space-12` (0.25rem to 3rem, 4px step) | All padding, margins and gaps |
| Shape | `--radius-sm` 4px, `--radius-md` 8px, `--radius-pill`, `--side-width` 15rem | Corners; width of the side panel |

Both fonts are installed from npm and bundled, so the app loads nothing from another site.

Buttons: `button` is the plain one, `button--primary` the main action, `button--danger` an action that raises a flag, `button--small` the size used inside a table row.

The dashboard tiles are `tiles` and `tiles__item`; `tiles__item--wide` makes a tile two columns wide for a long figure (revenue, units). Phase 12 added no token.

Rules that go with the tokens:

- Status always has text. Color and icon only repeat it.
- Tables use tabular numbers; numeric columns align right.
- Below 52rem wide the side panel becomes a bar across the top.
- Keyboard focus is always visible. Animation is limited to the loading skeleton and is off under `prefers-reduced-motion`.

## Tests

Vitest with Testing Library, in jsdom. Test files sit next to what they test, named `*.test.tsx`.

`src/test/helpers.tsx` has what a screen test needs:

- `stubApi({'GET /api/v1/toys': () => json(200, {...})})` replaces `fetch`. A call with no handler gets a `500` naming the missing stub. It returns the mock, to inspect requests.
- `renderApp('/toys')` renders the real app at a path, with an in-memory router and no retries. It returns the `router` and `queryClient`.
- To start signed in, call `setToken('any-string')` before `renderApp` and stub `GET /api/v1/me` with `json(200, meOf(FIN_001))`.
- `UNAUTHENTICATED` is a ready-made `401` handler.

`src/test/suppliers.ts` builds the supplier, factory and Flag bodies the supplier screen tests share (`supplierItem`, `factory`, `flag`).

`src/test/affected.ts` builds what the Affected toys and Dashboard tests share: `affectedToy`, `tracePath` (one flag and no alternate unless overridden), `affectedPage` (adds the totals up from its items), `summary`, and the empty bodies `NO_AFFECTED_TOYS` and `EMPTY_PAGE`.

`sessionStorage` is cleared and `fetch` is restored after every test.

| File | Covers |
|---|---|
| `components/DataTable.test.tsx` | The loading, empty and error states, retry, and rows |
| `components/shared.test.tsx` | `Pagination`, `SearchBox`, `StatusBadge` |
| `pages/AffectedToysPage.test.tsx` | The totals bar and rows; the trace for a single path, several paths on one toy, a path with two flags, a path with an alternate source and one without; landing pre-filtered by `supplier_id`, filtering by factory, the back button; a link with only `factory_id`; the two empty states; the error state and retry |
| `pages/FlagsPage.test.tsx` | Active and cleared flags with who, when and why; the status filter and search read from and written to the address; the two empty states; the error state |
| `pages/DashboardPage.test.tsx` | The tiles, the top five (and that it asks for `sort=revenue&limit=5`), the active flags (and `active=true&limit=10`); the "10 newest of 14" note; the three empty states; a failed summary beside working tables, and retry |
| `auth/session.test.tsx` | The redirect to login without a token, sign in, staying signed in after a reload, sign out, a failed sign-in, and the `401` redirect with the cache emptied |
| `pages/ToysPage.test.tsx` | The columns and status; search, filter and page read from the address (a reload), written to it, and undone by the back button; returning from a toy to the same list; the empty and error states |
| `pages/ToyDetailPage.test.tsx` | A toy with no flagged part, one with a flagged single-source part, one with a flagged source plus a clean alternate; "Toy not found"; the error state |
| `pages/SuppliersPage.test.tsx` | The columns; the three statuses; search, filter and page read from the address, written to it, and undone by the back button; returning from a supplier to the same list; the empty and error states |
| `pages/SupplierDetailPage.test.tsx` | The facts and factories with nothing flagged; a flagged supplier; a flagged factory under a clear supplier; "Supplier not found"; the error state |
| `components/FlagDialog.test.tsx` | Opened from Supplier detail against a stub that remembers flags: what the dialog says; confirm disabled for an empty and a whitespace-only reason; a successful flag; a successful unflag; a failed call and the retry; Cancel and Escape; a toy already in the cache showing as affected after its supplier is flagged |

A back-button step in a test is `await act(() => router.navigate(-1))`, with `router` from `renderApp`.
