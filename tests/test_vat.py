"""모든 DB 작업을 메모리로 대체해 신고 준비 흐름과 소유권을 검증합니다."""
import copy
import csv
import io
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import members, vat, admin_billing
from app.main import app

MEMBER = dict(id='member-one', business_name='테스트 상점', business_number='123-45-67890', tax_type='일반과세자', is_admin=False)
PERIOD = dict(period_start='2025-01-01', period_end='2025-06-30')
CHECKS = {key: True for key in ['business_details_checked', 'outside_ledger_checked', 'tax_treatment_checked', 'hometax_data_checked', 'attachments_checked']}


def transaction(id=1, **values):
    result = dict(id=id, user_id=MEMBER['id'], tx_date='2025-01-20', tx_type='매출', vendor_name='테스트 거래처', category='기타', supply_amount=10000, vat_amount=1000, total_amount=11000, payment_method='사업용카드', is_deductible=False, memo='')
    result.update(values)
    return result


class MemoryDB:
    def __init__(self, transactions=None):
        self.tables = dict(transactions=transactions or [], vat_filings=[], document_payment_orders=[], document_download_events=[],
                           service_fee_settings=[dict(id=admin_billing.FEE_ID, fee_amount=5000, currency='KRW', version=1)])
        self.ranges = []

    def table(self, name):
        return MemoryQuery(self, name)


class MemoryQuery:
    def __init__(self, db, name):
        self.db = db; self.name = name; self.filters = []; self.values = None
        self.mode = 'select'; self.order_key = None; self.desc = False; self.bounds = None

    def select(self, fields):
        return self

    def eq(self, field, value):
        self.filters.append(lambda row, f=field, v=value: row.get(f) == v)
        return self

    def in_(self, field, values):
        self.filters.append(lambda row: row.get(field) in values)
        return self

    def gte(self, field, value):
        self.filters.append(lambda row, f=field, v=value: row.get(f, '') >= v)
        return self

    def lte(self, field, value):
        self.filters.append(lambda row, f=field, v=value: row.get(f, '') <= v)
        return self

    def order(self, key, desc=False):
        self.order_key = key; self.desc = desc
        return self

    def range(self, start, end):
        self.bounds = (start, end); self.db.ranges.append((start, end))
        return self

    def insert(self, values):
        self.mode = 'insert'; self.values = values
        return self

    def update(self, values):
        self.mode = 'update'; self.values = values
        return self

    def execute(self):
        table = self.db.tables[self.name]
        if self.mode == 'insert':
            row = {"id": str(uuid4()), "created_at": '2025-07-01T00:00:00+00:00', "checks": {}, "events": [], **self.values}
            table.append(copy.deepcopy(row))
            return SimpleNamespace(data=[copy.deepcopy(row)])
        rows = [row for row in table if all(test(row) for test in self.filters)]
        if self.order_key:
            rows.sort(key=lambda row: row.get(self.order_key, ''), reverse=self.desc)
        if self.bounds:
            rows = rows[self.bounds[0]:self.bounds[1] + 1]
        if self.mode == 'update':
            for row in rows:
                row.update(copy.deepcopy(self.values))
        return SimpleNamespace(data=copy.deepcopy(rows))


class VatReportTests(unittest.TestCase):
    def test_period_limits(self):
        for period in [dict(period_start='2025-07-01', period_end='2025-01-01'), dict(period_start='2024-01-01', period_end='2025-12-31')]:
            with self.assertRaises(ValidationError):
                vat.FilingPeriod(**period)
        self.assertEqual(vat.FilingPeriod(**PERIOD).period_start, date(2025, 1, 1))

    def test_signed_balance_retains_refund_direction(self):
        rows = [transaction(), transaction(2, tx_type='매입', supply_amount=20000, vat_amount=2000, total_amount=22000, is_deductible=True), transaction(3, tx_type='매입', is_deductible=False)]
        report = vat.build_report(MEMBER, vat.FilingPeriod(**PERIOD), rows)
        self.assertEqual(report['summary']['ledger_vat_balance'], -1000)
        self.assertEqual(report['summary']['marked_nondeductible_vat'], 1000)
        self.assertEqual(report['summary']['purchase_count'], 2)

    def test_simplified_does_not_use_old_automatic_exemption_logic(self):
        report = vat.build_report(dict(MEMBER, tax_type='간이과세자'), vat.FilingPeriod(**PERIOD), [transaction()])
        self.assertIsNone(report['summary']['ledger_vat_balance'])
        self.assertTrue(any('간이과세자' in item for item in report['warnings']))

    def test_inconsistent_amounts_and_missing_business_are_blockers(self):
        report = vat.build_report(dict(MEMBER, business_number=''), vat.FilingPeriod(**PERIOD), [transaction(total_amount=100)])
        self.assertEqual(len(report['blocking_issues']), 2)
        self.assertEqual(report['summary']['sales_total'], 0)

    def test_blank_ledger_is_not_proof_of_no_activity(self):
        report = vat.build_report(MEMBER, vat.FilingPeriod(**PERIOD), [])
        self.assertTrue(any('무실적' in item for item in report['warnings']))

    def test_csv_text_neutralizes_formula_injection(self):
        for value in ['=HYPERLINK("x")', ' +SUM(1)', '-cmd', '@SUM(1)', '\t1+1']:
            self.assertTrue(vat.csv_text(value).startswith("'"))
        self.assertEqual(vat.csv_text('정상 거래처'), '정상 거래처')

    def test_false_checks_and_future_receipt_are_rejected(self):
        with self.assertRaises(ValidationError):
            vat.ReadyChecks(version=1, **dict(CHECKS, outside_ledger_checked=False))
        with self.assertRaises(ValidationError):
            vat.ReceiptReport(version=1, receipt_number='12345678', receipt_date=date.today() + timedelta(days=1), business_number='1234567890', **PERIOD, reported_tax_amount=0, receipt_checked=True)


class VatApiTests(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDB([transaction(), transaction(2, user_id='another-member'), transaction(3, tx_date='2025-07-01')])
        self.patch = patch.object(vat, 'supabase', self.db); self.patch.start(); self.addCleanup(self.patch.stop)
        billing_patch = patch.object(admin_billing, 'supabase', self.db)
        billing_patch.start(); self.addCleanup(billing_patch.stop)
        app.dependency_overrides[members.current_member] = lambda: MEMBER
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.client.close()

    def create(self):
        response = self.client.post('/vat/filings', json=PERIOD)
        self.assertEqual(response.status_code, 201)
        return response.json()

    def ready(self, filing, **extra):
        response = self.client.post(f"/vat/filings/{filing['id']}/ready", json=dict(version=filing['version'], **CHECKS, **extra))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_preview_scopes_member_period_and_sets_no_store(self):
        response = self.client.post('/vat/preview', json=PERIOD)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['transactions']), 1)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        response = self.client.post('/vat/preview', json=dict(PERIOD, user_id='another-member'))
        self.assertEqual(response.status_code, 422)

    def test_all_pages_loaded_without_default_1000_row_truncation(self):
        self.db.tables['transactions'] = [transaction(index) for index in range(1201)]
        response = self.client.post('/vat/preview', json=PERIOD)
        self.assertEqual(response.json()['summary']['sales_count'], 1201)
        self.assertEqual(self.db.ranges, [(0, 499), (500, 999), (1000, 1499)])

    def test_draft_ready_manual_receipt_workflow(self):
        filing = self.ready(self.create())
        self.assertEqual(filing['status'], 'ready')
        response = self.client.post(f"/vat/filings/{filing['id']}/receipt", json=dict(version=filing['version'], receipt_number='TEST-12345678', receipt_date=date.today().isoformat(), business_number='1234567890', **PERIOD, reported_tax_amount=-1000, receipt_checked=True))
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result['status'], 'receipt_recorded')
        self.assertEqual(result['receipt_verification'], 'user_reported')
        self.assertEqual(len(result['events']), 3)
        self.assertEqual(result['reported_tax_amount'], -1000)
        for action in ['refresh', 'cancel']:
            response = self.client.post(f"/vat/filings/{filing['id']}/{action}", json={'version': result['version']})
            self.assertEqual(response.status_code, 409)

    def test_receipt_requires_matching_business_and_period(self):
        filing = self.ready(self.create())
        payload = dict(version=filing['version'], receipt_number='TEST-12345678', receipt_date=date.today().isoformat(), business_number='0000000000', **PERIOD, reported_tax_amount=1000, receipt_checked=True)
        self.assertEqual(self.client.post(f"/vat/filings/{filing['id']}/receipt", json=payload).status_code, 422)
        payload['business_number'] = '1234567890'; payload['period_end'] = '2025-12-31'
        self.assertEqual(self.client.post(f"/vat/filings/{filing['id']}/receipt", json=payload).status_code, 422)

    def test_stale_version_cannot_overwrite(self):
        filing = self.create()
        self.ready(filing)
        response = self.client.post(f"/vat/filings/{filing['id']}/cancel", json={'version': 1})
        self.assertEqual(response.status_code, 409)

    def test_owner_required_even_for_another_administrator(self):
        filing = self.create()
        app.dependency_overrides[members.current_member] = lambda: dict(MEMBER, id='another-member', is_admin=True)
        for suffix in ['', '/export']:
            self.assertEqual(self.client.get(f"/vat/filings/{filing['id']}{suffix}").status_code, 404)
        self.assertEqual(self.client.get('/vat/filings').json()['items'], [])

    def test_ready_refresh_resets_checks_and_preserves_history(self):
        filing = self.ready(self.create())
        self.db.tables['transactions'].append(transaction(5))
        response = self.client.post(f"/vat/filings/{filing['id']}/refresh", json={'version': filing['version']})
        result = response.json()
        self.assertEqual(result['status'], 'draft')
        self.assertEqual(result['checks'], {})
        self.assertEqual(result['snapshot']['summary']['sales_count'], 2)
        self.assertEqual(len(result['events']), 3)

    def test_empty_ledger_needs_explicit_confirmation(self):
        self.db.tables['transactions'] = []
        filing = self.create()
        url = f"/vat/filings/{filing['id']}/ready"
        self.assertEqual(self.client.post(url, json=dict(version=1, **CHECKS)).status_code, 422)
        self.assertEqual(self.client.post(url, json=dict(version=1, **CHECKS, no_activity_confirmed=True)).status_code, 200)

    def test_receipt_cannot_be_registered_before_ready(self):
        filing = self.create()
        response = self.client.post(f"/vat/filings/{filing['id']}/receipt", json=dict(version=1, receipt_number='TEST-12345678', receipt_date=date.today().isoformat(), business_number='1234567890', **PERIOD, reported_tax_amount=1000, receipt_checked=True))
        self.assertEqual(response.status_code, 409)

    def test_json_and_csv_are_review_exports_and_escape_formulas(self):
        self.db.tables['transactions'][0]['vendor_name'] = '=HYPERLINK("x")'
        filing = self.create()
        self.ready(filing)
        self.db.tables['vat_filings'][0].update(final_tax_amount=1000, confirmed_at='2025-07-01', confirmed_by='reviewer', confirmation_note='Reviewed')
        self.client.post(f"/vat/filings/{filing['id']}/checkout")
        self.db.tables['document_payment_orders'][0].update(status='paid', provider='test', provider_payment_id='verified-test', payment_verified_at='2025-07-01')
        response = self.client.get(f"/vat/filings/{filing['id']}/export?format=csv")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'\xef\xbb\xbf'))
        rows = list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))
        self.assertEqual(rows[-1][2], '\'=HYPERLINK("x")')
        self.assertIn('검토자료', rows[0][0])
        self.assertEqual(response.headers['cache-control'], 'no-store')
        response = self.client.get(f"/vat/filings/{filing['id']}/export?format=json")
        self.assertEqual(response.json()['period_start'], PERIOD['period_start'])

    def test_member_checkout_requires_review_then_verified_member_payment(self):
        filing = self.create()
        url = f"/vat/filings/{filing['id']}"
        self.assertEqual(self.client.post(url + '/checkout').status_code, 409)
        self.ready(filing)
        self.db.tables['vat_filings'][0].update(final_tax_amount=1000, confirmed_at='2025-07-01', confirmed_by='reviewer', confirmation_note='Reviewed')
        response = self.client.post(url + '/checkout', json={'amount': 1, 'status': 'paid'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['order']['amount'], 5000)
        self.assertEqual(response.json()['order']['user_id'], MEMBER['id'])
        self.assertEqual(response.json()['order']['status'], 'pending')
        self.assertFalse(response.json()['can_download'])
        self.assertFalse(response.json()['pg_connected'])
        for format in ['csv', 'json', 'html']:
            self.assertEqual(self.client.get(url + '/export?format=' + format).status_code, 402)
        self.db.tables['document_payment_orders'][0]['status'] = 'paid'
        self.assertFalse(self.client.post(url + '/checkout').json()['can_download'])
        self.assertEqual(self.client.get(url + '/export').status_code, 402)
        self.assertEqual(len(self.db.tables['document_payment_orders']), 1)

    def test_member_cannot_checkout_another_members_filing(self):
        filing = self.create()
        self.db.tables['vat_filings'][0]['user_id'] = 'another-member'
        self.assertEqual(self.client.post(f"/vat/filings/{filing['id']}/checkout").status_code, 404)

    def test_no_automatic_submission_endpoint_or_confirmation(self):
        info = self.client.get('/vat/connection').json()
        self.assertFalse(info['automatic_submission'])
        self.assertEqual(info['mode'], 'hometax_manual')
        self.assertEqual(self.client.post(f'/vat/filings/{uuid4()}/submit').status_code, 404)

    def test_protected_routes_and_static_asset(self):
        app.dependency_overrides.clear()
        for path in ['/vat/connection', '/vat/filings']:
            self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.post('/vat/preview', json=PERIOD).status_code, 401)
        self.assertEqual(self.client.get('/assets/vat.js').status_code, 200)

    def test_database_failures_do_not_expose_private_values(self):
        with patch.object(vat, 'supabase') as db:
            db.table.return_value.select.return_value.eq.return_value.order.return_value.range.return_value.execute.side_effect = RuntimeError('private-value')
            response = self.client.get('/vat/filings')
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('private-value', response.text)


if __name__ == '__main__':
    unittest.main()
