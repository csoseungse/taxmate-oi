import unittest
from datetime import date
from types import SimpleNamespace
from urllib.parse import quote
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import evidence, members, receipt_ai
from app.main import app
from app.models import LedgerCreateRequest
from test_evidence import EvidenceDB, PNG, PDF
from test_vat import MEMBER


def extracted(**changes):
    values = dict(transaction_count=1, currency='KRW', tx_date='2025-01-20', vendor_name='테스트 상점', total_amount=11000,
        supply_amount=10000, vat_amount=1000, payment_method='카드', category='소모품', memo=None,
        confidence='high', needs_review=[])
    values.update(changes)
    return receipt_ai.ExtractedReceipt(**values)


class ReceiptModelTests(unittest.TestCase):
    def test_explicit_zero_tax_is_preserved_and_mismatch_rejected(self):
        model = LedgerCreateRequest(tx_date='2025-01-20', tx_type='매입', total_amount=10000, supply_amount=10000, vat_amount=0)
        self.assertEqual(model.vat_amount, 0)
        for values in [dict(supply_amount=1000), dict(supply_amount=1000, vat_amount=10)]:
            with self.assertRaises(ValidationError):
                LedgerCreateRequest(tx_date='2025-01-20', tx_type='매입', total_amount=11000, **values)

    def test_missing_amounts_multiple_foreign_low_confidence_do_not_auto_register(self):
        for changes in [dict(supply_amount=None, vat_amount=None), dict(vat_amount=2000), dict(transaction_count=2),
                        dict(currency='other'), dict(confidence='low'), dict(tx_date=None), dict(vendor_name=None),
                        dict(tx_date='2099-01-01'), dict(needs_review=['취소 증빙'])]:
            result = receipt_ai.result_fields(extracted(**changes), '매입', uuid4())
            self.assertFalse(result['can_auto_register'])
            self.assertTrue(result['warnings'])

    def test_high_confidence_single_transaction_and_no_deduction_inference(self):
        result = receipt_ai.result_fields(extracted(), '매출', uuid4())
        self.assertTrue(result['can_auto_register'])
        self.assertEqual(result['fields']['tx_type'], '매출')
        self.assertFalse(result['fields']['is_deductible'])
        self.assertEqual(result['fields']['supply_amount'], 10000)


class ReceiptApiTests(unittest.TestCase):
    def setUp(self):
        self.db = EvidenceDB()
        self.patches = [patch.object(evidence, 'supabase', self.db), patch.object(receipt_ai, 'supabase', self.db), patch('app.main.supabase', self.db)]
        for p in self.patches: p.start(); self.addCleanup(p.stop)
        self.ai_patch = patch.object(receipt_ai, 'openai_client'); self.ai = self.ai_patch.start(); self.addCleanup(self.ai_patch.stop)
        self.parse = self.ai.with_options.return_value.responses.parse
        self.parse.return_value = SimpleNamespace(output_parsed=extracted())
        app.dependency_overrides[members.current_member] = lambda: MEMBER
        self.client = TestClient(app)

    def tearDown(self): app.dependency_overrides.clear(); self.client.close()

    def analyze(self, data=PNG, mime='image/png', name='영수증.png', consent=True):
        return self.client.post(f'/ledger/analyze-evidence?consent={str(consent).lower()}&tx_type=매입', content=data,
            headers={'Content-Type': mime, 'X-File-Name': quote(name)})

    def test_image_uses_structured_output_and_not_persistent_files(self):
        response = self.analyze()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()['can_auto_register'])
        call = self.parse.call_args.kwargs
        self.assertFalse(call['store'])
        self.assertEqual(call['text_format'], receipt_ai.ExtractedReceipt)
        self.assertEqual(call['input'][1]['content'][1]['type'], 'input_image')
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(len(self.db.tables['transactions']), 1)  # 인식 API 자체는 장부를 쓰지 않습니다.

    def test_pdf_input_is_sent_as_pdf(self):
        self.assertEqual(self.analyze(PDF, 'application/pdf', 'receipt.pdf').status_code, 200)
        content = self.parse.call_args.kwargs['input'][1]['content'][1]
        self.assertEqual(content['type'], 'input_file')
        self.assertTrue(content['file_data'].startswith('data:application/pdf;base64,'))

    def test_consent_format_and_size_fail_before_paid_call(self):
        self.assertEqual(self.analyze(consent=False).status_code, 422)
        self.assertEqual(self.analyze(b'fake').status_code, 415)
        self.assertEqual(self.analyze(PNG + b'x' * (5 * 1024 * 1024)).status_code, 413)
        self.parse.assert_not_called()

    def test_refusal_and_api_failure_do_not_expose_contents_or_register(self):
        self.parse.return_value = SimpleNamespace(output_parsed=None)
        self.assertEqual(self.analyze().status_code, 502)
        self.parse.side_effect = RuntimeError('private-ai-detail')
        response = self.analyze()
        self.assertEqual(response.status_code, 502)
        self.assertNotIn('private-ai-detail', response.text)
        self.assertEqual(len(self.db.tables['transactions']), 1)

    def test_recognition_create_original_and_retry_do_not_duplicate(self):
        result = self.analyze().json()
        payload = result['fields']
        first = self.client.post('/ledger/create', json=payload)
        self.assertEqual(first.status_code, 200, first.text)
        transaction = first.json()['data']
        self.assertEqual(transaction['supply_amount'], 10000)
        self.assertEqual(transaction['vat_amount'], 1000)
        second = self.client.post('/ledger/create', json=payload)
        self.assertEqual(second.json()['data']['id'], transaction['id'])
        self.assertEqual(len(self.db.tables['transactions']), 2)
        # 동일 원본을 다시 인식하면 유료 분석을 반복하지 않습니다.
        existing = self.analyze().json()
        self.assertTrue(existing['already_registered'])
        self.assertEqual(self.parse.call_count, 1)
        # 테스트 DB의 거래 ID는 UUID이므로 원본 첨부 라우트용 숫자 ID를 부여합니다.
        self.db.tables['transactions'][-1]['id'] = 2
        for _ in range(2):
            response = self.client.post('/ledger/2/attachments', content=PNG, headers={'Content-Type': 'image/png', 'X-File-Name': quote('영수증.png'), 'X-Upload-ID': result['attachment_upload_id']})
            self.assertEqual(response.status_code, 201)
        self.assertEqual(self.db.store.upload_calls, 1)
        self.assertEqual(len(self.db.tables['ledger_attachments']), 1)

    def test_same_request_with_changed_values_returns_conflict(self):
        payload = self.analyze().json()['fields']
        self.assertEqual(self.client.post('/ledger/create', json=payload).status_code, 200)
        payload['total_amount'] = 22000; payload['supply_amount'] = 20000; payload['vat_amount'] = 2000
        self.assertEqual(self.client.post('/ledger/create', json=payload).status_code, 409)
        self.assertEqual(len(self.db.tables['transactions']), 2)

    def test_explicit_zero_vat_does_not_get_recomputed(self):
        self.parse.return_value = SimpleNamespace(output_parsed=extracted(total_amount=10000, supply_amount=10000, vat_amount=0))
        payload = self.analyze().json()['fields']
        result = self.client.post('/ledger/create', json=payload)
        self.assertEqual(result.json()['data']['vat_amount'], 0)


if __name__ == '__main__': unittest.main()
