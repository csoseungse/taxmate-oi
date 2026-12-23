"""관리자 화면 API는 외부 DB와 PG를 호출하지 않고 검증합니다."""
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from app import admin_billing as billing, members, vat
from app.main import app
from test_vat import MemoryDB, MEMBER, PERIOD, CHECKS, transaction


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDB([transaction()])
        for module in (billing, vat):
            replacement = patch.object(module, 'supabase', self.db)
            replacement.start(); self.addCleanup(replacement.stop)
        app.dependency_overrides[members.current_member] = lambda: MEMBER
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app); self.addCleanup(self.client.close)
        self.filing = self.client.post('/vat/filings', json=PERIOD).json()
        self.id = self.filing['id']
        self.client.post(f'/vat/filings/{self.id}/ready', json=dict(version=1, **CHECKS))

    def admin(self):
        app.dependency_overrides[members.current_member] = lambda: dict(MEMBER, id='admin', is_admin=True)

    def finalize(self, amount=-1000, version=2):
        return self.client.post(f'/admin/vat/filings/{self.id}/finalize', json=dict(
            version=version, final_tax_amount=amount, confirmation_note='증빙 검토 완료', review_completed=True))

    def test_all_admin_endpoints_require_admin(self):
        paths = ['/admin/settings/document-fee', '/admin/payments', '/admin/vat/filings',
                 f'/admin/vat/filings/{self.id}', f'/admin/vat/filings/{self.id}/downloads',
                 f'/admin/vat/filings/{self.id}/transactions/1/attachments',
                 f'/admin/vat/filings/{self.id}/attachments/{uuid4()}/content']
        for path in paths:
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.finalize().status_code, 403)
        self.assertEqual(self.client.put('/admin/settings/document-fee', json={'version': 1, 'fee_amount': 3000}).status_code, 403)
        self.assertEqual(self.client.post(f'/admin/vat/filings/{self.id}/request-revision', json={'version': 2, 'note': '보완'}).status_code, 403)

    def test_review_list_hides_transactions_and_drafts(self):
        self.admin()
        rows = self.client.get('/admin/vat/filings').json()['items']
        self.assertEqual(len(rows), 1); self.assertNotIn('snapshot', rows[0])
        self.db.tables['vat_filings'][0]['status'] = 'draft'
        self.assertEqual(self.client.get('/admin/vat/filings').json()['items'], [])
        self.assertEqual(self.client.get(f'/admin/vat/filings/{self.id}').status_code, 404)

    def test_fixed_tier_schedule_and_legacy_single_fee_cannot_override_it(self):
        self.admin()
        for amount in (0, -1, 10000001, True):
            self.assertEqual(self.client.put('/admin/settings/document-fee', json={'version': 1, 'fee_amount': amount}).status_code, 422)
        schedule = self.client.get('/admin/settings/document-fee').json()
        self.assertEqual(schedule['pricing_mode'], 'vat_tiers')
        self.assertEqual([tier['fee_amount'] for tier in schedule['fee_tiers']], [5000, 10000, 30000])
        self.assertEqual([tier['upper_tax_amount'] for tier in schedule['fee_tiers']], [1000000, 2000000, None])
        self.assertEqual(self.client.put('/admin/settings/document-fee', json={'version': 1, 'fee_amount': 3000}).status_code, 409)
        self.assertEqual(self.client.put('/admin/settings/document-fee', json={'version': 1, 'fee_amount': 6000}).status_code, 409)

    def test_checkout_fee_boundaries_use_confirmed_vat_not_client_amount(self):
        row = self.db.tables['vat_filings'][0]
        row.update(confirmed_at='2026-01-01', confirmed_by='reviewer', document_revision=1)
        for tax, expected in [(-9000000, 5000), (0, 5000), (999999, 5000), (1000000, 5000),
                              (1000001, 10000), (1999999, 10000), (2000000, 10000),
                              (2000001, 30000), (999999999999, 30000)]:
            with self.subTest(tax=tax):
                self.db.tables['document_payment_orders'].clear()
                row['final_tax_amount'] = tax
                response = self.client.post(f'/vat/filings/{self.id}/checkout', json={'amount': 1, 'final_tax_amount': 0})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['order']['amount'], expected)
                self.assertEqual(response.json()['order']['fee_settings_version'], billing.FEE_POLICY_VERSION)
                self.assertEqual(response.json()['order']['status'], 'pending')
                self.assertFalse(response.json()['pg_connected'])
                self.assertFalse(response.json()['can_download'])

    def test_existing_quote_is_not_repriced_and_no_legacy_setting_is_needed(self):
        self.db.tables['service_fee_settings'].clear()
        row = self.db.tables['vat_filings'][0]
        row.update(final_tax_amount=3000000, confirmed_at='2026-01-01', confirmed_by='reviewer')
        first = self.client.post(f'/vat/filings/{self.id}/checkout').json()['order']
        self.assertEqual(first['amount'], 30000)
        self.db.tables['document_payment_orders'][0]['amount'] = 7000
        repeated = self.client.post(f'/vat/filings/{self.id}/checkout').json()
        self.assertEqual(repeated['order']['id'], first['id'])
        self.assertEqual(repeated['order']['amount'], 7000)
        self.assertIn('기존 주문', repeated['fee_notice'])

    def test_noninteger_confirmed_amount_cannot_create_payment(self):
        row = self.db.tables['vat_filings'][0]
        row.update(confirmed_at='2026-01-01', confirmed_by='reviewer')
        for amount in [True, '1000000', 1000000.5]:
            with self.subTest(amount=amount):
                row['final_tax_amount'] = amount
                self.assertEqual(self.client.post(f'/vat/filings/{self.id}/checkout').status_code, 409)
                self.assertEqual(self.db.tables['document_payment_orders'], [])

    def test_signed_final_amount_then_member_checkout(self):
        self.admin()
        self.assertEqual(self.finalize().status_code, 200)
        self.assertEqual(self.finalize(version=2).status_code, 409)
        app.dependency_overrides[members.current_member] = lambda: MEMBER
        quote = self.client.post(f'/vat/filings/{self.id}/checkout').json()
        self.assertEqual(quote['final_tax_amount'], -1000)
        self.assertEqual(quote['order']['user_id'], MEMBER['id'])
        self.assertFalse(quote['can_download'])
        self.db.tables['service_fee_settings'][0]['fee_amount'] = 9999
        repeated = self.client.post(f'/vat/filings/{self.id}/checkout').json()
        self.assertEqual(repeated['order']['id'], quote['order']['id'])
        self.assertEqual(repeated['order']['amount'], 5000)

    def test_revision_request_invalidates_confirmation(self):
        self.admin(); self.assertEqual(self.finalize(amount=0).status_code, 200)
        response = self.client.post(f'/admin/vat/filings/{self.id}/request-revision', json={'version': 3, 'note': '누락 증빙 보완'})
        self.assertEqual(response.status_code, 200)
        row = response.json(); self.assertEqual(row['status'], 'draft')
        self.assertIsNone(row['confirmed_at']); self.assertIsNone(row['final_tax_amount'])
        self.assertEqual(row['events'][-1]['note'], '누락 증빙 보완')
        app.dependency_overrides[members.current_member] = lambda: MEMBER
        self.assertEqual(self.client.post(f'/vat/filings/{self.id}/checkout').status_code, 409)

    def test_receipt_recorded_cannot_return_to_draft(self):
        self.admin(); self.db.tables['vat_filings'][0]['status'] = 'receipt_recorded'
        response = self.client.post(f'/admin/vat/filings/{self.id}/request-revision', json={'version': 2, 'note': '보완'})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.db.tables['vat_filings'][0]['status'], 'receipt_recorded')

    def test_explicit_review_required_and_amount_is_not_inferred(self):
        self.admin()
        payload = dict(version=2, confirmation_note='검토', final_tax_amount=0, review_completed=False)
        self.assertEqual(self.client.post(f'/admin/vat/filings/{self.id}/finalize', json=payload).status_code, 422)
        del payload['final_tax_amount']; payload['review_completed'] = True
        self.assertEqual(self.client.post(f'/admin/vat/filings/{self.id}/finalize', json=payload).status_code, 422)
        self.assertIsNone(self.db.tables['vat_filings'][0].get('confirmed_at'))

    def test_paid_documents_cannot_be_revised_or_finalized(self):
        self.admin(); self.finalize()
        row = self.db.tables['vat_filings'][0]
        self.db.tables['document_payment_orders'].append(dict(filing_id=self.id, user_id=MEMBER['id'],
            document_revision=row['document_revision'], status='paid', provider='test', provider_payment_id='verified',
            payment_verified_at='2025-07-01', currency='KRW', amount=5000))
        self.assertEqual(self.finalize(version=3).status_code, 409)
        self.assertEqual(self.client.post(f'/admin/vat/filings/{self.id}/request-revision', json={'version': 3, 'note': '보완'}).status_code, 409)

    def test_download_history_records_only_paid_exports(self):
        self.admin(); self.finalize()
        row = self.db.tables['vat_filings'][0]
        app.dependency_overrides[members.current_member] = lambda: MEMBER
        url = f'/vat/filings/{self.id}/export?format=json'
        self.assertEqual(self.client.get(url).status_code, 402)
        self.assertEqual(self.db.tables['document_download_events'], [])
        self.db.tables['document_payment_orders'].append(dict(filing_id=self.id, user_id=MEMBER['id'],
            document_revision=row['document_revision'], status='paid', provider='test', provider_payment_id='verified',
            payment_verified_at='2025-07-01', currency='KRW', amount=5000))
        self.assertEqual(self.client.get(url).status_code, 200)
        self.admin()
        history = self.client.get(f'/admin/vat/filings/{self.id}/downloads').json()['items']
        self.assertEqual(len(history), 1); self.assertEqual(history[0]['format'], 'json')
        self.assertEqual(history[0]['document_revision'], row['document_revision'])

    def test_evidence_is_limited_to_snapshot_transactions(self):
        self.admin(); self.db.tables['ledger_attachments'] = []
        self.assertEqual(self.client.get(f'/admin/vat/filings/{self.id}/transactions/1/attachments').json()['items'], [])
        self.assertEqual(self.client.get(f'/admin/vat/filings/{self.id}/transactions/999/attachments').status_code, 404)
        self.assertEqual(self.client.get(f'/admin/vat/filings/{self.id}/attachments/{uuid4()}/content').status_code, 404)

    def test_page_and_assets_are_served(self):
        for path in ['/', '/assets/admin.js', '/assets/theme.css', '/assets/vat.js']:
            self.assertEqual(self.client.get(path).status_code, 200)


if __name__ == '__main__':
    unittest.main()
