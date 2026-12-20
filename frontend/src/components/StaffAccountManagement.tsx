import { useEffect, useRef, useState, type FormEvent } from 'react'
import './staff-account-management.css'

const roles = [
  ['recruiter', 'Recruiter'],
  ['interviewer', 'Interviewer'],
  ['hiring_manager', 'Hiring manager'],
  ['management', 'Management'],
  ['admin', 'Administrator'],
] as const

type Role = typeof roles[number][0]
type Staff = {
  user_id: string
  email: string
  display_name: string
  role: Role
  active: boolean
  revision: number
}
type Editor = { kind: 'create' } | { kind: 'edit'; staff: Staff }
type ListState = { kind: 'loading' } | { kind: 'ready'; staff: Staff[] } | { kind: 'error'; message: string }
const endpoint = '/api/staff/admin/accounts'

class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function roleName(role: Role) {
  return roles.find(([value]) => value === role)?.[1] ?? role
}

function isStaff(value: unknown): value is Staff {
  if (typeof value !== 'object' || value === null) return false
  const s = value as Record<string, unknown>
  return typeof s.user_id === 'string' && typeof s.email === 'string' &&
    typeof s.display_name === 'string' && typeof s.active === 'boolean' &&
    typeof s.revision === 'number' && Number.isInteger(s.revision) &&
    roles.some(([value]) => value === s.role)
}

async function request(accessToken: string, url: string, signal: AbortSignal, method = 'GET', body?: object): Promise<unknown> {
  const response = await fetch(url, {
    method, signal, cache: 'no-store',
    headers: {
      Authorization: `Bearer ${accessToken}`,
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  })
  const result: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = typeof result === 'object' && result !== null && 'detail' in result && typeof result.detail === 'string'
      ? result.detail : ''
    throw new ApiError(response.status,
      response.status === 401 ? 'Your session has expired. Sign in again.' :
      response.status === 403 ? 'Administrator access is required.' :
      response.status === 422 ? (detail || 'Check the account details.') :
      response.status === 409 ? (detail || 'This account changed. Refresh the list.') :
      detail || 'The staff account service is unavailable. Refresh before retrying.')
  }
  return result
}

export default function StaffAccountManagement({ accessToken, adminId }: { accessToken: string; adminId: string }) {
  const [list, setList] = useState<ListState>({ kind: 'loading' })
  const [editor, setEditor] = useState<Editor | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [mustRefresh, setMustRefresh] = useState(false)
  const pending = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const data = await request(accessToken, endpoint, controller.signal)
        if (!Array.isArray(data) || !data.every(isStaff)) throw new Error('Unexpected response')
        if (!controller.signal.aborted) {
          setList({ kind: 'ready', staff: data })
          setMustRefresh(false)
        }
      } catch (e) {
        if (!controller.signal.aborted) setList({ kind: 'error', message: e instanceof ApiError ? e.message : 'Could not load staff accounts.' })
      }
    }
    void load()
    return () => controller.abort()
  }, [accessToken, attempt])

  useEffect(() => () => pending.current?.abort(), [accessToken])

  function refresh() {
    setEditor(null)
    setError('')
    setList({ kind: 'loading' })
    setAttempt(n => n + 1)
  }

  function openEditor(next: Editor) {
    setError('')
    setMessage('')
    setEditor(next)
  }

  async function mutate(url: string, method: string, body: object, success: string) {
    if (pending.current || mustRefresh) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const data = await request(accessToken, url, controller.signal, method, body)
      if (!isStaff(data)) throw new Error('Unexpected response')
      if (controller.signal.aborted) return
      setMessage(success)
      refresh()
    } catch (e) {
      if (controller.signal.aborted) return
      if (e instanceof ApiError && [401, 403].includes(e.status)) {
        setList({ kind: 'error', message: e.message })
        setEditor(null)
      } else {
        setError(e instanceof ApiError ? e.message : 'The result could not be confirmed. Refresh before retrying.')
        if (!(e instanceof ApiError) || ![422, 409].includes(e.status)) setMustRefresh(true)
        if (e instanceof ApiError && e.status === 409) setMustRefresh(true)
      }
    } finally {
      if (pending.current === controller) pending.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editor || pending.current || mustRefresh) return
    const form = event.currentTarget
    const data = new FormData(form)
    const common = { display_name: String(data.get('display_name') ?? '').trim(), role: String(data.get('role') ?? '') }
    if (editor.kind === 'create') {
      const password = String(data.get('password') ?? '')
      const input = form.elements.namedItem('password')
      if (input instanceof HTMLInputElement) input.value = ''
      await mutate(endpoint, 'POST', { ...common, email: String(data.get('email') ?? '').trim(), password }, 'Staff account created.')
    } else {
      const staff = editor.staff
      await mutate(`${endpoint}/${encodeURIComponent(staff.user_id)}`, 'PATCH', {
        ...common,
        role: staff.user_id === adminId ? staff.role : common.role,
        expected_revision: staff.revision, expected_role: staff.role,
      }, 'Staff account updated.')
    }
  }

  async function deactivate(staff: Staff) {
    if (busy || staff.user_id === adminId || mustRefresh || !staff.active) return
    if (!window.confirm(`Deactivate staff access for ${staff.email}? Their staff permissions will be revoked.`)) return
    setEditor(null)
    await mutate(`${endpoint}/${encodeURIComponent(staff.user_id)}/deactivate`, 'POST', {
      expected_revision: staff.revision, expected_role: staff.role,
    }, 'Staff access deactivated.')
  }

  const editing = editor?.kind === 'edit' ? editor.staff : null

  return (
    <section className="staff-accounts" aria-labelledby="staff-accounts-heading">
      <div className="staff-accounts__header">
        <h2 id="staff-accounts-heading">Manage staff accounts</h2>
        <div className="staff-accounts__actions">
          <button type="button" disabled={busy || list.kind === 'loading'} onClick={refresh}>Refresh</button>
          {list.kind === 'ready' && <button type="button" className="staff-accounts__primary" disabled={busy || mustRefresh || editor !== null} onClick={() => openEditor({ kind: 'create' })}>Create staff account</button>}
        </div>
      </div>
      {message && <p className="staff-accounts__success" role="status">{message}</p>}
      {error && <p className="staff-accounts__error" role="alert">{error}</p>}
      {list.kind === 'loading' && <p role="status">Loading staff accounts…</p>}
      {list.kind === 'error' && <p className="staff-accounts__error" role="alert">{list.message}</p>}
      {list.kind === 'ready' && <>
        {editor && <form className="staff-accounts__form" key={editing?.user_id ?? 'create'} onSubmit={submit}>
          <h3>{editing ? 'Edit staff account' : 'Create staff account'}</h3>
          <fieldset disabled={busy || mustRefresh}>
            <label>Full name<input name="display_name" type="text" maxLength={120} defaultValue={editing?.display_name ?? ''} required /></label>
            {editing ? <p className="staff-accounts__email">{editing.email}</p> : <>
              <label>Work email<input name="email" type="email" autoComplete="off" maxLength={254} required /></label>
              <label>Initial password<input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={128} required /></label>
              <p className="staff-accounts__muted">Use a unique password and provide it through an approved private channel.</p>
            </>}
            <label>Role<select name="role" defaultValue={editing?.role ?? 'recruiter'} disabled={editing?.user_id === adminId}>
              {roles.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
            <div className="staff-accounts__actions">
              <button type="submit" className="staff-accounts__primary">{busy ? 'Saving…' : editing ? 'Save changes' : 'Create account'}</button>
              <button type="button" onClick={() => { setEditor(null); setError('') }}>Cancel</button>
            </div>
          </fieldset>
        </form>}
        {list.staff.length === 0 ? <p>No staff accounts found.</p> : <div className="staff-accounts__table-scroll" tabIndex={0} aria-label="Staff accounts table">
          <table>
            <thead><tr><th scope="col">Staff member</th><th scope="col">Role</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
            <tbody>{list.staff.map(staff => <tr key={staff.user_id}>
              <td><strong>{staff.display_name || staff.email}</strong>{staff.display_name && <span className="staff-accounts__muted">{staff.email}</span>}{staff.user_id === adminId && <span className="staff-accounts__muted">Your account</span>}</td>
              <td>{roleName(staff.role)}</td>
              <td><span className={`staff-accounts__status ${staff.active ? 'is-active' : 'is-inactive'}`}>{staff.active ? 'Active' : 'Inactive'}</span></td>
              <td>{staff.active && <div className="staff-accounts__actions">
                <button type="button" disabled={busy || mustRefresh || editor !== null} onClick={() => openEditor({ kind: 'edit', staff })}>Edit</button>
                {staff.user_id !== adminId && <button type="button" className="staff-accounts__danger" disabled={busy || mustRefresh || editor !== null} onClick={() => void deactivate(staff)}>Deactivate</button>}
              </div>}</td>
            </tr>)}</tbody>
          </table>
        </div>}
      </>}
    </section>
  )
}
