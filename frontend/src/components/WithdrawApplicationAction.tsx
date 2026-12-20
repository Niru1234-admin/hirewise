import { useEffect, useId, useRef, useState } from 'react'
import type { RefObject } from 'react'

const activeStages = new Set(['submitted', 'screening', 'shortlisted'])
const buttonClass = 'candidate-page__button'

type Props = {
  applicationId: string
  vacancyTitle: string
  status?: string | null
  accessToken: string
  pendingWithdrawals: RefObject<Set<string>>
  onWithdrawn: (applicationId: string, vacancyTitle: string) => void
  onReload: () => void
}

type WithdrawalState =
  | { kind: 'idle' | 'confirm' | 'saving' }
  | { kind: 'error'; message: string; recovery: 'reload' | 'sign-in' | 'retry' }

export default function WithdrawApplicationAction({
  applicationId, vacancyTitle, status, accessToken, pendingWithdrawals, onWithdrawn, onReload,
}: Props) {
  const [state, setState] = useState<WithdrawalState>({ kind: 'idle' })
  const panelId = useId()
  const pending = useRef<AbortController | null>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const cancelButton = useRef<HTMLButtonElement>(null)
  const errorMessage = useRef<HTMLParagraphElement>(null)
  const restoreFocus = useRef(false)

  useEffect(() => () => pending.current?.abort(), [])

  useEffect(() => {
    if (state.kind === 'confirm') cancelButton.current?.focus()
    if (state.kind === 'error') errorMessage.current?.focus()
    if (state.kind === 'idle' && restoreFocus.current) {
      restoreFocus.current = false
      trigger.current?.focus()
    }
  }, [state.kind])

  function cancel() {
    if (pending.current) return
    restoreFocus.current = true
    setState({ kind: 'idle' })
  }

  async function withdraw() {
    // The table and mobile list share the same application and request lock.
    const pendingIds = pendingWithdrawals.current
    if (pendingIds.has(applicationId)) return
    const controller = new AbortController()
    pendingIds.add(applicationId)
    pending.current = controller
    setState({ kind: 'saving' })

    try {
      const path = `/api/me/applications/${encodeURIComponent(applicationId)}/withdraw`
      const response = await fetch(path, {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}` },
        cache: 'no-store',
        signal: controller.signal,
      })

      if (controller.signal.aborted) return
      if (response.status === 409 || response.status === 404) {
        setState({ kind: 'error', message: 'Reload your applications to see the current status.', recovery: 'reload' })
        return
      }
      if (response.status === 401) {
        setState({ kind: 'error', message: 'Your session has expired. Sign in again to continue.', recovery: 'sign-in' })
        return
      }
      if (response.status !== 200) throw new Error('Withdrawal request failed')

      const result: { application_id?: string; status?: string } = await response.json()
      if (controller.signal.aborted) return
      if (result?.application_id !== applicationId || result.status !== 'withdrawn') {
        throw new Error('Unexpected withdrawal response')
      }
      onWithdrawn(applicationId, vacancyTitle)
    } catch {
      if (!controller.signal.aborted) {
        setState({ kind: 'error', message: 'Could not confirm the withdrawal. Try again.', recovery: 'retry' })
      }
    } finally {
      pending.current = null
      pendingIds.delete(applicationId)
    }
  }

  if (!status || !activeStages.has(status)) return null

  const expanded = state.kind !== 'idle'
  const saving = state.kind === 'saving'
  const recovery = state.kind === 'error' ? state.recovery : undefined

  return (
    <div
      className="candidate-page__withdraw"
      data-withdraw-open={expanded || undefined}
      onKeyDown={event => {
        if (event.key === 'Escape' && expanded && !saving) cancel()
      }}
    >
      <button
        ref={trigger}
        type="button"
        className={expanded ? 'candidate-page__withdraw-trigger' : buttonClass}
        aria-expanded={expanded}
        aria-controls={panelId}
        disabled={saving}
        onClick={expanded ? cancel : () => setState({ kind: 'confirm' })}
      >
        Withdraw application
      </button>
      <div
        id={panelId}
        hidden={!expanded}
        role="group"
        aria-labelledby={`${panelId}-question`}
        className="candidate-page__withdraw-panel"
      >
        <h2 id={`${panelId}-question`}>Withdraw this application?</h2>
        <p>You will stop being considered for {vacancyTitle}. This cannot be undone.</p>
        {state.kind === 'error' && <p ref={errorMessage} tabIndex={-1} role="alert">{state.message}</p>}
        <div className="candidate-page__stack">
          {recovery === 'reload' && (
            <button type="button" className={buttonClass} onClick={onReload}>Reload applications</button>
          )}
          {recovery !== 'reload' && recovery !== 'sign-in' && (
            <button
              type="button"
              className={buttonClass + ' candidate-page__button--primary'}
              aria-disabled={saving}
              onClick={() => {
                if (!saving) void withdraw()
              }}
            >
              {saving ? 'Withdrawing…' : recovery === 'retry' ? 'Try again' : 'Withdraw'}
            </button>
          )}
          <button ref={cancelButton} type="button" className={buttonClass} disabled={saving} onClick={cancel}>
            Cancel
          </button>
        </div>
      </div>
    </div>
  )
}
