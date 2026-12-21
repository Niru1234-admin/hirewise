import { useEffect, useRef, useState, type FormEvent } from 'react'
import StaffPortalLayout, { StaffBack, StaffBadge, StaffHeading, StaffTable, type StaffSection, type StaffWorkspaceProps } from './StaffPortalLayout'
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
const sections = ['dashboard', 'accounts', 'permissions'] as const
const capabilities = [
  ['Sign in / sign out', 'Allowed', 'Allowed', 'Allowed', 'Allowed', 'Allowed'],
  ['Manage vacancies', 'Assigned', '—', '—', '—', '—'],
  ['Screening criteria', 'Assigned', '—', '—', '—', '—'],
  ['Review CVs and scores', 'Assigned', '—', '—', '—', '—'],
  ['Screening decisions', 'Assigned', '—', '—', '—', '—'],
  ['Staff access and roles', '—', '—', '—', '—', 'Allowed'],
] as const

function RolePermissions() {
  return (
    <>
      <StaffHeading title="Roles & permissions" description="Review authorised responsibilities for each staff role." />
      <section className="staff-panel staff-list">
        <h2>Role access matrix</h2>
        <StaffTable label="Role access matrix">
          <thead><tr><th scope="col">Capability</th><th scope="col">Recruiter / HR</th>
            <th scope="col">Interviewer</th><th scope="col">Hiring manager</th><th scope="col">Management</th><th scope="col">Admin</th></tr></thead>
          <tbody>{capabilities.map(([label, ...access]) => (
            <tr key={label}><th scope="row">{label}</th>
              {access.map((permission, index) => <td key={index}>{permission}</td>)}
            </tr>
          ))}</tbody>
        </StaffTable>
      </section>
    </>
  )
}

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

export default function StaffAccountManagement(props: StaffWorkspaceProps) {
  const { accessToken, user: { id: adminId } } = props
  const [section, setSection] = useState<StaffSection>('dashboard')
  const [search, setSearch] = useState('')
  const [roleFilter, setRoleFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const confirmation = useRef<HTMLDialogElement>(null)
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
    setSection('accounts')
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
    confirmation.current?.close()
    await mutate(`${endpoint}/${encodeURIComponent(staff.user_id)}/deactivate`, 'POST', {
      expected_revision: staff.revision, expected_role: staff.role,
    }, 'Staff access deactivated.')
  }

  function navigate(next: StaffSection) {
    if (pending.current) return
    setSection(next)
    setEditor(null)
    setError('')
  }

  const editing = editor?.kind === 'edit' ? editor.staff : null
  const readOnly = Boolean(editing && !editing.active)
  const dashboard = section === 'dashboard'
  const query = search.trim().toLowerCase()
  const filtered = list.kind === 'ready' ? (dashboard ? list.staff.slice(0, 3) : list.staff.filter(staff =>
    (!query || `${staff.display_name} ${staff.email}`.toLowerCase().includes(query))
    && (!roleFilter || staff.role === roleFilter)
    && (!statusFilter || staff.active === (statusFilter === 'active')),
  )) : []

  return (
    <StaffPortalLayout {...props} sections={sections} section={section} navigate={navigate} busy={busy}>
      {section === 'permissions' ? <RolePermissions /> : <>
        {editor && <StaffBack onClick={() => navigate('accounts')} disabled={busy}>Back to staff accounts</StaffBack>}
        <StaffHeading
          title={editing ? editing.display_name || editing.email : editor ? 'Create staff account'
            : dashboard ? 'Administrator Dashboard' : 'Staff accounts'}
          description={editing ? `${editing.email} · ${editing.active ? 'Active' : 'Deactivated'} staff account`
            : editor ? 'Create an authorised employee account and assign a staff role.'
              : dashboard ? 'Manage staff accounts and role access.'
                : 'Create, review and deactivate authorised Surge Global staff accounts.'}
          action={!editor && <button type="button" className="staff-button staff-button--primary"
            disabled={busy || mustRefresh || list.kind !== 'ready'}
            onClick={() => openEditor({ kind: 'create' })}>Create staff account</button>}
        />
        {message && <p className="staff-feedback" role="status">{message}</p>}
        {error && <p className="staff-feedback staff-feedback--error" role="alert">{error}</p>}
        {mustRefresh && <button type="button" className="staff-button" onClick={refresh}>Refresh staff accounts</button>}
        {list.kind === 'loading' && <p className="staff-panel staff-state" role="status">Loading staff accounts…</p>}
        {list.kind === 'error' && <div className="staff-panel staff-state">
          <p role="alert">{list.message}</p>
          <button type="button" className="staff-button" onClick={refresh}>Try again</button>
        </div>}
        {list.kind === 'ready' && (editor ? (
          <div className={editing ? 'staff-panel staff-split staff-account-editor' : 'staff-panel staff-form-card'}>
            <form className="staff-form staff-split__main" key={editing?.user_id ?? 'create'} onSubmit={submit}>
              <h2>{editing ? 'Role and account details' : 'Account details'}</h2>
              <fieldset disabled={busy || mustRefresh || readOnly} className="staff-form">
                <label>Full name<input name="display_name" type="text" maxLength={120}
                  placeholder="Enter staff member name" defaultValue={editing?.display_name} required /></label>
                <label>Work email<input name="email" type="email" autoComplete="off" maxLength={254}
                  placeholder="name@company.com" defaultValue={editing?.email} readOnly={Boolean(editing)} required /></label>
                {!editing && <label>Initial password<input name="password" type="password" autoComplete="new-password"
                  minLength={12} maxLength={128} required aria-describedby="staff-initial-password" />
                  <span id="staff-initial-password" className="staff-muted">Use a unique password with at least 12 characters. Share it through an approved private channel.</span>
                </label>}
                <label>Staff role<select name="role" defaultValue={editing?.role ?? ''} required disabled={editing?.user_id === adminId}>
                  <option value="" disabled>Select role</option>
                  {roles.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select></label>
                {!readOnly && <div className="staff-form-actions">
                  <button type="button" className="staff-button" onClick={() => navigate('accounts')}>Cancel</button>
                  <button type="submit" className="staff-button staff-button--primary">
                    {busy ? 'Saving…' : editing ? 'Save changes' : 'Create account'}
                  </button>
                </div>}
              </fieldset>
            </form>
            {editing && <aside className="staff-split__side staff-account-status">
              <h2>Account status</h2>
              <p><StaffBadge value={editing.active ? 'active' : 'deactivated'} /></p>
              <p>Deactivation prevents future staff access while preserving relevant audit records.</p>
              {editing.user_id === adminId && <p>You are signed in to this account.</p>}
              {editing.active && editing.user_id !== adminId && (
                <button type="button" className="staff-button" disabled={busy || mustRefresh}
                  onClick={() => confirmation.current?.showModal()}>Deactivate account</button>
              )}
              <dialog ref={confirmation} className="staff-dialog" aria-labelledby="staff-deactivate-heading">
                <h2 id="staff-deactivate-heading">Deactivate staff account?</h2>
                <p>Staff access for {editing.email} will be revoked.</p>
                <div className="staff-form-actions">
                  <button type="button" className="staff-button" onClick={() => confirmation.current?.close()}>Cancel</button>
                  <button type="button" className="staff-button staff-button--primary"
                    onClick={() => void deactivate(editing)}>Deactivate account</button>
                </div>
              </dialog>
            </aside>}
          </div>
        ) : <>
          {!dashboard && <div className="staff-panel staff-filters staff-account-filters">
            <label>Search accounts<input type="search" value={search}
              placeholder="Search name or email" onChange={event => setSearch(event.target.value)} /></label>
            <label>Role<select value={roleFilter} onChange={event => setRoleFilter(event.target.value)}>
              <option value="">All staff roles</option>
              {roles.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
            <label>Status<select value={statusFilter} onChange={event => setStatusFilter(event.target.value)}>
              <option value="">All statuses</option><option value="active">Active</option><option value="deactivated">Deactivated</option>
            </select></label>
          </div>}
          <section className="staff-panel staff-list" aria-label="Staff accounts">
            <header className="staff-panel-heading">
              <h2>Staff accounts</h2>
              {dashboard ? <button type="button" className="staff-link" onClick={() => navigate('accounts')}>View all</button>
                : <button type="button" className="staff-link" onClick={refresh}>Refresh</button>}
            </header>
            {filtered.length === 0 ? <p role="status">{list.staff.length ? 'No staff accounts match these filters.' : 'No staff accounts found.'}</p> : (
              <StaffTable label="Staff accounts" compact>
                <thead><tr><th scope="col">Staff member</th><th scope="col">Role</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead>
                <tbody>{filtered.map(staff => <tr key={staff.user_id}>
                  <th scope="row">
                    {staff.display_name || staff.email}
                    {staff.display_name && <small>{staff.email}</small>}
                  </th>
                  <td>{roleName(staff.role)}</td>
                  <td><StaffBadge value={staff.active ? 'active' : 'deactivated'} /></td>
                  <td><button type="button" className="staff-link" disabled={busy || mustRefresh}
                    onClick={() => openEditor({ kind: 'edit', staff })}>Manage<span className="sr-only"> {staff.display_name || staff.email}</span></button></td>
                </tr>)}</tbody>
              </StaffTable>
            )}
          </section>
        </>)}
      </>}
    </StaffPortalLayout>
  )
}
