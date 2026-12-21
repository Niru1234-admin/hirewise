"""Mocked contract tests: no real Auth call or database write."""
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import UUID

import httpx
import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient
from account import Account, get_my_account
import staff_account_admin as api
import staff_role_access as gates

ADMIN = UUID(int=1)
WORKER = UUID(int=2)
CANDIDATE = UUID(int=3)
NEW = UUID(int=4)
BASE = '/api/staff/admin/accounts'


class MemoryDatabase:
    def __init__(self):
        self.users = {ADMIN: 'admin@example.com', WORKER: 'worker@example.com', CANDIDATE: 'candidate@example.com'}
        self.roles = {ADMIN: 'admin', WORKER: 'interviewer'}
        self.directory = {ADMIN: ('Admin', 'admin', 1), WORKER: ('Worker', 'interviewer', 1)}
        self.audit = []
        self.fail_on = None
        self.safe_deactivation = True

    @contextmanager
    def transaction(self):
        previous = deepcopy((self.roles, self.directory, self.audit))
        try:
            yield
        except Exception:
            self.roles, self.directory, self.audit = previous
            raise

    def row(self, uid):
        if uid not in self.roles and uid not in self.directory:
            return None
        name, last, rev = self.directory.get(uid, ('', self.roles.get(uid), 0))
        return (uid, self.users[uid], name, self.roles.get(uid, last), uid in self.roles, rev)

    def execute(self, sql, params=()):
        if self.fail_on == sql:
            raise psycopg.OperationalError('private database error')
        result = Mock()
        row = None
        if sql == gates.ROLE_SQL:
            row = (1,) if self.roles.get(params[0]) == params[1] else None
        elif sql == api.ADMIN_LOCK:
            row = (1,) if self.roles.get(params[0]) == 'admin' else None
        elif sql in (api.WRITE_LOCK, api.ROLE_DELETE_TABLE_LOCK):
            pass
        elif sql == api.TARGET_LOCK:
            role = self.roles.get(params[0])
            row = (role,) if role else None
        elif sql == api.ONE:
            row = self.row(params[0])
        elif sql == api.LIST:
            result.fetchall.return_value = [self.row(uid) for uid in set(self.roles) | set(self.directory)]
        elif sql == api.EMAIL_EXISTS:
            row = (1,) if params[0] in self.users.values() else None
        elif sql == api.VERIFY_CREATED:
            row = (1,) if self.users.get(params[0]) == params[1] else None
        elif sql == api.INSERT_ROLE:
            self.roles[params[0]] = params[1]
        elif sql == api.INSERT_DIRECTORY:
            self.directory[params[0]] = (params[1], params[2], 1)
        elif sql == api.UPDATE_ROLE:
            self.roles[params[1]] = params[0]
        elif sql == api.DELETE_ROLE:
            if self.safe_deactivation:
                del self.roles[params[0]]
                row = (params[0],)
        elif sql == api.INSERT_AUDIT_EVENT:
            self.audit.append(params)
        elif sql == api.SAVE_DIRECTORY:
            uid, name, role, _, _inactive = params
            self.directory[uid] = (name, role, self.directory.get(uid, ('', role, 0))[2]+1)
        else:
            raise AssertionError('Unexpected query')
        result.fetchone.return_value = row
        return result


class StaffAdminTests(TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(api.router)
        self.app.include_router(gates.router)
        self.actor = ADMIN
        self.db = MemoryDatabase()
        self.app.dependency_overrides[get_my_account] = lambda: Account(id=self.actor, email=self.db.users[self.actor])
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        for module in (api, gates):
            patcher = patch.object(module, 'db_connection', side_effect=lambda: nullcontext(self.db))
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(api, 'create_auth_user', side_effect=self.create_identity)
        self.provider = patcher.start()
        self.addCleanup(patcher.stop)
        self.payload = {'display_name':'Test Staff', 'email':'new@example.com', 'password':'a-long-test-password-5!', 'role':'management'}

    def create_identity(self, fields):
        self.db.users[NEW] = fields.email
        return NEW

    def snapshot(self, role='interviewer', revision=1):
        return {'expected_role': role, 'expected_revision': revision}

    def test_list_only_staff_no_password(self):
        r = self.client.get(BASE)
        self.assertEqual(r.status_code, 200)
        self.assertEqual({x['email'] for x in r.json()}, {'admin@example.com','worker@example.com'})
        self.assertNotIn('password', r.text)
        self.assertEqual(r.headers['cache-control'], 'private, no-store')

    def test_all_operations_require_admin(self):
        for actor in (WORKER, CANDIDATE):
            self.actor = actor
            for method, url, body in [('GET', BASE, None), ('POST', BASE, self.payload), ('PATCH', f'{BASE}/{WORKER}', {'display_name':'X','role':'admin',**self.snapshot()}), ('POST', f'{BASE}/{WORKER}/deactivate', self.snapshot())]:
                response = self.client.request(method, url, json=body)
                self.assertEqual(response.status_code, 403)
        self.provider.assert_not_called()

    def test_signed_out(self):
        self.app.dependency_overrides.clear()
        self.assertEqual(self.client.get(BASE).status_code, 401)
        self.assertEqual(self.client.post(BASE, json=self.payload).status_code, 401)
        self.provider.assert_not_called()

    def test_create_new_identity_and_role(self):
        r = self.client.post(BASE, json=self.payload)
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()['role'], 'management')
        self.assertTrue(r.json()['active'])
        self.assertEqual(self.db.roles[NEW], 'management')
        self.assertEqual(self.db.audit, [(ADMIN, NEW, 'created', None, 'management')])
        self.assertNotIn(self.payload['password'], r.text)

    def test_existing_candidate_cannot_be_promoted_by_create(self):
        r = self.client.post(BASE, json={**self.payload, 'email':'candidate@example.com'})
        self.assertEqual(r.status_code, 409)
        self.assertNotIn(CANDIDATE, self.db.roles)
        self.provider.assert_not_called()

    def test_invalid_payload_no_password_echo(self):
        for payload in ({**self.payload, 'role':'superuser'}, {**self.payload, 'password':'short'}, {**self.payload, 'extra': 'not allowed'}):
            r = self.client.post(BASE, json=payload)
            self.assertEqual(r.status_code, 422)
            self.assertNotIn(payload['password'], r.text)
        self.provider.assert_not_called()

    def test_role_change_revokes_old_role(self):
        r = self.client.patch(f'{BASE}/{WORKER}', json={'display_name':'Renamed', 'role':'management', **self.snapshot()})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['revision'], 2)
        self.assertEqual(self.db.audit, [(ADMIN, WORKER, 'updated', 'interviewer', 'management')])
        self.actor = WORKER
        self.assertEqual(self.client.get('/api/staff/access/interviewer').status_code, 403)
        self.assertEqual(self.client.get('/api/staff/access/management').status_code, 200)

    def test_deactivate_preserves_identity_and_directory_but_revokes_access(self):
        r = self.client.post(f'{BASE}/{WORKER}/deactivate', json=self.snapshot())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(r.json()['active'])
        self.assertIn(WORKER, self.db.users)
        self.assertIn(WORKER, self.db.directory)
        self.assertNotIn(WORKER, self.db.roles)
        self.assertEqual(self.db.audit, [(ADMIN, WORKER, 'deactivated', 'interviewer', None)])
        self.assertEqual(self.client.post(f'{BASE}/{WORKER}/deactivate', json=self.snapshot()).status_code, 409)
        self.actor = WORKER
        self.assertEqual(self.client.get('/api/staff/access/interviewer').status_code, 403)

    def test_deactivation_refuses_unsafe_fk_and_rolls_back_directory(self):
        self.db.safe_deactivation = False
        before = deepcopy(self.db.directory)
        response = self.client.post(f'{BASE}/{WORKER}/deactivate', json=self.snapshot())
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.db.roles[WORKER], 'interviewer')
        self.assertEqual(self.db.directory, before)

    def test_self_role_change_and_deactivation_rejected(self):
        r = self.client.patch(f'{BASE}/{ADMIN}', json={'display_name':'Admin','role':'recruiter',**self.snapshot('admin')})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.client.post(f'{BASE}/{ADMIN}/deactivate', json=self.snapshot('admin')).status_code, 409)
        self.assertEqual(self.db.roles[ADMIN], 'admin')

    def test_stale_form_conflict(self):
        r = self.client.patch(f'{BASE}/{WORKER}', json={'display_name':'No','role':'management',**self.snapshot(revision=0)})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.db.roles[WORKER], 'interviewer')

    def test_create_failure_after_auth_does_not_grant_role(self):
        self.db.fail_on = api.INSERT_DIRECTORY
        r = self.client.post(BASE, json=self.payload)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn('private database error', r.text)
        self.assertIn(NEW, self.db.users)
        self.assertNotIn(NEW, self.db.roles)
        self.assertNotIn(NEW, self.db.directory)

    def test_audit_failure_rolls_back_a_permission_change(self):
        self.db.fail_on = api.INSERT_AUDIT_EVENT
        response = self.client.patch(f'{BASE}/{WORKER}', json={
            'display_name': 'Renamed', 'role': 'management', **self.snapshot(),
        })
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.db.roles[WORKER], 'interviewer')
        self.assertEqual(self.db.directory[WORKER], ('Worker', 'interviewer', 1))
        self.assertEqual(self.db.audit, [])

    def test_auth_provider_failure_grants_nothing(self):
        self.provider.side_effect = api.fail(503, 'Auth unavailable.')
        r = self.client.post(BASE, json=self.payload)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn(NEW, self.db.roles)

    def test_mismatched_auth_database_identity_grants_nothing(self):
        self.provider.side_effect = None
        self.provider.return_value = NEW
        r = self.client.post(BASE, json=self.payload)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn(NEW, self.db.roles)


class AuthProviderTests(TestCase):
    def setUp(self):
        self.fields = api.StaffCreate(display_name='Test', email='test@example.com', password='a-long-test-password-5!', role='recruiter')
        self.env = patch.dict('os.environ', {'SUPABASE_URL':'https://unit-test.supabase.co', 'STAFF_ADMIN_SECRET_KEY':'sb_secret_mock', 'STAFF_ADMIN_DEV_PROVISIONING':'true'}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    @patch.object(api.httpx, 'post')
    def test_provider_request(self, post):
        post.return_value = httpx.Response(200, json={'id':str(NEW),'email':'test@example.com'})
        self.assertEqual(api.create_auth_user(self.fields), NEW)
        args, kwargs = post.call_args
        self.assertEqual(args[0], 'https://unit-test.supabase.co/auth/v1/admin/users')
        self.assertEqual(kwargs['headers']['apikey'], 'sb_secret_mock')
        self.assertNotIn('Authorization', kwargs['headers'])
        self.assertTrue(kwargs['json']['email_confirm'])
        self.assertNotIn('role', kwargs['json'])
        self.assertFalse(kwargs['follow_redirects'])

    @patch.object(api.httpx, 'post')
    def test_provider_only_allows_hosted_supabase_and_explicit_loopback(self, post):
        post.return_value = httpx.Response(200, json={'id': str(NEW), 'email': 'test@example.com'})
        with patch.dict('os.environ', {'SUPABASE_URL': 'http://127.0.0.1:54321'}):
            self.assertEqual(api.create_auth_user(self.fields), NEW)
        self.assertEqual(post.call_args.args[0], 'http://127.0.0.1:54321/auth/v1/admin/users')
        self.assertFalse(post.call_args.kwargs['trust_env'])
        post.reset_mock()
        for url in ('http://10.0.0.2:54321', 'https://not-supabase.example.com', 'http://127.0.0.1:54321/path'):
            with self.subTest(url=url), patch.dict('os.environ', {'SUPABASE_URL': url}):
                with self.assertRaises(api.HTTPException) as caught:
                    api.create_auth_user(self.fields)
                self.assertEqual(caught.exception.status_code, 503)
        post.assert_not_called()

    @patch.object(api.httpx, 'post')
    def test_provider_disabled(self, post):
        with patch.dict('os.environ', {'STAFF_ADMIN_DEV_PROVISIONING':'false'}):
            with self.assertRaises(api.HTTPException) as caught:
                api.create_auth_user(self.fields)
        self.assertEqual(caught.exception.status_code, 503)
        post.assert_not_called()

    @patch.object(api.httpx, 'post')
    def test_provider_duplicate(self, post):
        post.return_value = httpx.Response(422, json={'code':'email_exists'})
        with self.assertRaises(api.HTTPException) as caught:
            api.create_auth_user(self.fields)
        self.assertEqual(caught.exception.status_code, 409)

    @patch.object(api.httpx, 'post')
    def test_provider_timeout(self, post):
        post.side_effect = httpx.ReadTimeout('sensitive error')
        with self.assertRaises(api.HTTPException) as caught:
            api.create_auth_user(self.fields)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertNotIn('sensitive error', caught.exception.detail)
