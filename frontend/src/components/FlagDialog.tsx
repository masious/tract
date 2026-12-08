import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'

import { api, errorMessage, unwrap, type Schemas } from '../api/client'
import { invalidateFlagDependent } from '../api/queries'
import { formatDate, formatNumber } from '../lib/format'

/** What the dialog is about to flag or unflag. */
export interface FlagRequest {
  action: 'flag' | 'unflag'
  kind: 'supplier' | 'factory'
  id: string
  code: string
  name: string
  /** Toys that use the target: what the flag affects. */
  toyCount: number
  /** The flag being cleared, shown when `action` is `unflag`. */
  activeFlag?: Schemas['FlagOut'] | null
}

/** The API's limit on a reason, counted after trimming. */
const REASON_MAX = 1000

function send({ action, kind, id }: FlagRequest, reason: string): Promise<unknown> {
  const body = { reason }
  if (kind === 'supplier') {
    const params = { path: { supplier_id: id } }
    return action === 'flag'
      ? unwrap(api.POST('/api/v1/suppliers/{supplier_id}/flag', { params, body }))
      : unwrap(api.POST('/api/v1/suppliers/{supplier_id}/unflag', { params, body }))
  }
  const params = { path: { factory_id: id } }
  return action === 'flag'
    ? unwrap(api.POST('/api/v1/factories/{factory_id}/flag', { params, body }))
    : unwrap(api.POST('/api/v1/factories/{factory_id}/unflag', { params, body }))
}

function usage(count: number, kind: FlagRequest['kind']): string {
  if (count === 0) return `No toys use this ${kind}.`
  return count === 1 ? `1 toy uses this ${kind}.` : `${formatNumber(count)} toys use this ${kind}.`
}

function consequence({ action, kind, toyCount }: FlagRequest): string {
  if (action === 'flag') {
    if (toyCount === 0) return 'Flagging it changes no toy today, and stays in the flag history.'
    return toyCount === 1 ? 'Flagging it marks that toy as affected.' : 'Flagging it marks all of them as affected.'
  }
  return kind === 'supplier'
    ? 'Clearing the flag leaves any flag on one of its factories active.'
    : 'Clearing the flag leaves a flag on its supplier active.'
}

/** The one dialog for flagging and unflagging a supplier or a factory. It names
 *  the target, says how many toys use it, and needs a reason before it will
 *  confirm. On success it refetches everything a flag can change, then closes. */
export function FlagDialog({ request, onClose }: { request: FlagRequest; onClose: () => void }) {
  const { action, kind, code, name, toyCount, activeFlag } = request
  const queryClient = useQueryClient()
  const [reason, setReason] = useState('')
  const panel = useRef<HTMLDivElement>(null)
  const field = useRef<HTMLTextAreaElement>(null)
  const titleId = useId()
  const aboutId = useId()
  const reasonId = useId()
  const hintId = useId()

  const mutation = useMutation({
    mutationFn: (text: string) => send(request, text),
    onSuccess: async () => {
      await invalidateFlagDependent(queryClient)
      onClose()
    },
  })
  const busy = mutation.isPending
  const trimmed = reason.trim()

  // Focus starts in the reason and returns to the button that opened the dialog.
  useEffect(() => {
    const opener = document.activeElement
    field.current?.focus()
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus()
    }
  }, [])

  function submit(event: FormEvent) {
    event.preventDefault()
    if (trimmed && !busy) mutation.mutate(trimmed)
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      event.stopPropagation()
      if (!busy) onClose()
      return
    }
    if (event.key !== 'Tab' || !panel.current) return
    // Keep Tab inside the dialog.
    const stops = panel.current.querySelectorAll<HTMLElement>('textarea, button:not(:disabled)')
    const first = stops[0]
    const last = stops[stops.length - 1]
    if (!first || !last) return
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first.focus()
    }
  }

  const verb = action === 'flag' ? 'Flag' : 'Unflag'

  return (
    <div
      className="dialog-scrim"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onClose()
      }}
    >
      <div
        ref={panel}
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={aboutId}
        onKeyDown={onKeyDown}
      >
        <h2 id={titleId}>
          {verb} {kind} {code}
        </h2>
        <div id={aboutId} className="dialog__about">
          <p className="dialog__target">{name}</p>
          <p>
            <strong>{usage(toyCount, kind)}</strong> {consequence(request)}
          </p>
          {action === 'unflag' && activeFlag ? (
            <p className="dialog__flag">
              Flagged {formatDate(activeFlag.flagged_at)} by {activeFlag.flagged_by.display_name}: {activeFlag.reason}
            </p>
          ) : null}
        </div>

        <form className="dialog__form" onSubmit={submit}>
          <div className="field">
            <label htmlFor={reasonId}>{action === 'flag' ? 'Reason for the flag' : 'Reason for clearing the flag'}</label>
            <textarea
              ref={field}
              id={reasonId}
              rows={4}
              required
              maxLength={REASON_MAX}
              aria-describedby={hintId}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
            <p id={hintId} className="field__hint">
              Required. Kept in the flag history with your name and the time.
            </p>
          </div>

          {mutation.isError ? (
            <div className="alert" role="alert">
              <p>
                <strong>The {kind} was not {action === 'flag' ? 'flagged' : 'unflagged'}.</strong>{' '}
                {errorMessage(mutation.error)}
              </p>
            </div>
          ) : null}

          <div className="dialog__actions">
            <button type="button" className="button" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button
              type="submit"
              className={action === 'flag' ? 'button button--danger' : 'button button--primary'}
              disabled={!trimmed || busy}
            >
              {busy ? 'Saving…' : `${verb} ${kind}`}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
