import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from postgrest.exceptions import APIError

from app import members
from app.main import app
from app.models import MemberCreate, MemberUpdate

ID = '00000000-0000-0000-0000-000000000001'
PROFILE = dict(email='test@example.com', business_name='테스트', tax_type='일반과세자')


class MemberTests(unittest.TestCase):
    def test_password_hash(self):
        encoded = members.hash_password('example-password')
        self.assertTrue(members.verify_password('example-password', encoded))
        self.assertFalse(members.verify_password('wrong', encoded))
        self.assertFalse(members.verify_password('wrong', None))
        self.assertNotEqual(encoded, members.hash_password('example-password'))

    def test_input_validation(self):
        for overrides in [dict(username='BAD!'), dict(password='short'), dict(email='invalid'), dict(business_name='   ')]:
            values = dict(PROFILE, username='tester', password='example-password')
            values.update(overrides)
            with self.assertRaises(ValidationError):
                MemberCreate(**values)

    def test_permissions(self):
        with self.assertRaises(HTTPException) as result:
            members.authorize_target(UUID(ID), {'id': 'other', 'is_admin': False})
        self.assertEqual(result.exception.status_code, 403)
        with self.assertRaises(HTTPException):
            members.admin_member({'is_admin': False})

    def test_unauthenticated_routes_and_static_files(self):
        with TestClient(app) as client:
            for path in ['/auth/me', '/members', '/ledger/list', '/tax/estimate']:
                self.assertEqual(client.get(path).status_code, 401)
            self.assertEqual(client.post('/tax/ask', json={'question': 'test'}).status_code, 401)
            for path in ['/', '/health', '/assets/members.js', '/assets/theme.css', '/assets/taxmate.svg']:
                self.assertEqual(client.get(path).status_code, 200)

    @patch.object(members, 'supabase')
    def test_login_stores_only_token_hash(self, db):
        db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [dict(id=ID, password_hash=members.hash_password('example-password'))]
        result = members.login(members.LoginRequest(username='tester', password='example-password'))
        stored = db.table.return_value.insert.call_args.args[0]
        self.assertEqual(stored['token_hash'], members.token_hash(result['access_token']))
        self.assertNotEqual(stored['token_hash'], result['access_token'])
        self.assertEqual(stored['user_id'], ID)

    @patch('app.main.supabase')
    def test_ledger_ignores_other_user_id(self, db):
        db.table.return_value.select.return_value.order.return_value.limit.return_value.eq.return_value.execute.return_value.data = []
        app.dependency_overrides[members.current_member] = lambda: {'id': ID, 'is_admin': False}
        try:
            with TestClient(app) as client:
                self.assertEqual(client.get('/ledger/list?user_id=another-user').status_code, 200)
            db.table.return_value.select.return_value.order.return_value.limit.return_value.eq.assert_called_with('user_id', ID)
        finally:
            app.dependency_overrides.clear()

    @patch.object(members, 'supabase')
    def test_invalid_login(self, db):
        db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []
        with self.assertRaises(HTTPException) as result:
            members.login(members.LoginRequest(username='tester', password='incorrect'))
        self.assertEqual(result.exception.status_code, 401)

    @patch.object(members, 'supabase')
    def test_create_never_returns_hash(self, db):
        db.table.return_value.insert.return_value.execute.return_value.data = [dict(PROFILE, id=ID, username='tester', password_hash='hidden')]
        result = members.create_member(MemberCreate(**PROFILE, username='tester', password='example-password'))
        self.assertNotIn('password_hash', result)
        stored = db.table.return_value.insert.call_args.args[0]
        self.assertNotIn('password', stored)
        self.assertEqual(UUID(stored['id']).version, 4)
        self.assertTrue(stored['password_hash'].startswith('scrypt$'))

    @patch.object(members, 'supabase')
    def test_registration_supports_legacy_required_name(self, db):
        execute = db.table.return_value.insert.return_value.execute
        execute.side_effect = [
            APIError({'code': '23502', 'message': 'null value in column "name" of relation "users" violates not-null constraint', 'details': None, 'hint': None}),
            SimpleNamespace(data=[dict(PROFILE, id=ID, username='tester')]),
        ]
        result = members.create_member(MemberCreate(**PROFILE, username='tester', password='example-password'))
        calls = db.table.return_value.insert.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertNotIn('name', calls[0].args[0])
        self.assertEqual(calls[1].args[0]['name'], 'tester')
        self.assertEqual(calls[0].args[0]['password_hash'], calls[1].args[0]['password_hash'])
        self.assertEqual(result['id'], ID)
        self.assertNotIn('password_hash', result)

    @patch.object(members, 'supabase')
    def test_other_required_columns_are_not_retried(self, db):
        db.table.return_value.insert.return_value.execute.side_effect = APIError({
            'code': '23502', 'message': 'null value in column "email" violates not-null constraint',
            'details': None, 'hint': None,
        })
        with self.assertRaises(HTTPException):
            members.create_member(MemberCreate(**PROFILE, username='tester', password='example-password'))
        self.assertEqual(db.table.return_value.insert.call_count, 1)

    @patch.object(members, 'supabase')
    def test_registration_db_errors_are_actionable_and_private(self, db):
        payload = MemberCreate(**PROFILE, username='tester', password='example-password')
        for code, status, expected in [
            ('23505', 409, '이미 사용 중'),
            ('42703', 503, 'sql/members.sql'),
            ('42P01', 503, 'sql/members.sql'),
            ('PGRST204', 503, 'sql/members.sql'),
            ('PGRST205', 503, 'sql/members.sql'),
            ('42501', 503, 'service_role'),
            ('23514', 503, '관리자에게 문의'),
        ]:
            with self.subTest(code=code):
                db.table.return_value.insert.return_value.execute.side_effect = APIError({
                    'code': code, 'message': 'private database details',
                    'details': 'private input', 'hint': None,
                })
                with self.assertRaises(HTTPException) as result:
                    members.create_member(payload)
                self.assertEqual(result.exception.status_code, status)
                self.assertIn(expected, result.exception.detail)
                self.assertNotIn('private', result.exception.detail)

    @patch.object(members, 'supabase')
    def test_password_change_revokes_sessions(self, db):
        db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [dict(PROFILE, id=ID)]
        db.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [dict(PROFILE, id=ID)]
        members.update_member(UUID(ID), MemberUpdate(**PROFILE, password='new-password-123'), {'id': ID, 'is_admin': False})
        db.table.assert_any_call('member_sessions')
        db.table.return_value.delete.return_value.eq.assert_called_with('user_id', ID)

    @patch.object(members, 'supabase')
    def test_expired_session_rejected(self, db):
        db.table.return_value.select.return_value.eq.return_value.gt.return_value.execute.return_value.data = []
        with self.assertRaises(HTTPException) as result:
            members.current_member(SimpleNamespace(credentials='expired'))
        self.assertEqual(result.exception.status_code, 401)


if __name__ == '__main__':
    unittest.main()
