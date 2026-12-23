import base64
import unittest
from types import SimpleNamespace
from urllib.parse import quote
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import evidence, members
from app.main import app
from test_vat import MemoryDB, MemoryQuery, MEMBER, transaction

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jL1kAAAAASUVORK5CYII=')
PDF = b'%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF'


class EvidenceQuery(MemoryQuery):
    def delete(self):
        self.mode = 'delete'; return self

    def execute(self):
        if self.mode == 'delete':
            rows = [row for row in self.db.tables[self.name] if all(test(row) for test in self.filters)]
            self.db.tables[self.name] = [row for row in self.db.tables[self.name] if row not in rows]
            return SimpleNamespace(data=rows)
        return super().execute()


class FakeStore:
    def __init__(self):
        self.files = {}; self.upload_calls = 0; self.fail_upload = False; self.fail_remove = False

    def upload(self, path, body, file_options):
        self.upload_calls += 1
        if self.fail_upload: raise RuntimeError('private-storage-detail')
        self.files[path] = body

    def download(self, path): return self.files[path]

    def remove(self, paths):
        if self.fail_remove: raise RuntimeError('private-storage-detail')
        for path in paths: self.files.pop(path, None)


class EvidenceDB(MemoryDB):
    def __init__(self):
        super().__init__([transaction()])
        self.tables['ledger_attachments'] = []
        self.store = FakeStore()
        self.storage = SimpleNamespace(from_=lambda bucket: self.store)

    def table(self, name): return EvidenceQuery(self, name)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.db = EvidenceDB()
        self.patcher = patch.object(evidence, 'supabase', self.db); self.patcher.start(); self.addCleanup(self.patcher.stop)
        app.dependency_overrides[members.current_member] = lambda: MEMBER
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear(); self.client.close()

    def upload(self, body=PNG, name='영수증.png', mime='image/png', upload_id=None, transaction_id=1):
        return self.client.post(f'/ledger/{transaction_id}/attachments', content=body,
            headers={'Content-Type': mime, 'X-File-Name': quote(name), 'X-Upload-ID': str(upload_id or uuid4())})

    def test_upload_list_and_private_download(self):
        result = self.upload()
        self.assertEqual(result.status_code, 201, result.text)
        self.assertNotIn('storage_path', result.json())
        files = self.client.get('/ledger/1/attachments')
        self.assertEqual(files.headers['cache-control'], 'no-store')
        self.assertEqual(len(files.json()['items']), 1)
        self.assertNotIn('content_hash', files.json()['items'][0])
        response = self.client.get(f"/ledger/attachments/{result.json()['id']}/content")
        self.assertEqual(response.content, PNG)
        self.assertEqual(response.headers['x-content-type-options'], 'nosniff')
        self.assertIn('attachment;', response.headers['content-disposition'])
        self.assertEqual(response.headers['cache-control'], 'no-store')

    def test_pdf_and_filename_are_validated(self):
        self.assertEqual(self.upload(PDF, '../receipt.pdf', 'application/pdf').status_code, 201)
        self.assertEqual(self.db.tables['ledger_attachments'][0]['original_name'], 'receipt.pdf')
        for body, name, mime in [(b'<script>x</script>', 'x.png', 'image/png'), (PNG, 'x.svg', 'image/svg+xml'), (PNG, 'x.pdf', 'application/pdf'), (PDF, 'x.pdf', 'text/html')]:
            self.assertEqual(self.upload(body, name, mime).status_code, 415)
        self.assertEqual(self.upload(b'').status_code, 422)

    def test_size_limit_stops_upload(self):
        self.assertEqual(self.upload(b'x' * (evidence.MAX_BYTES + 1)).status_code, 413)
        self.assertEqual(self.db.store.upload_calls, 0)

    def test_owner_required_for_upload_list_download_delete(self):
        result = self.upload().json()
        app.dependency_overrides[members.current_member] = lambda: dict(MEMBER, id='other', is_admin=True)
        self.assertEqual(self.upload().status_code, 404)
        self.assertEqual(self.client.get('/ledger/1/attachments').status_code, 404)
        self.assertEqual(self.client.get(f"/ledger/attachments/{result['id']}/content").status_code, 404)
        self.assertEqual(self.client.delete(f"/ledger/attachments/{result['id']}").status_code, 404)

    def test_retry_uses_same_id_without_duplicate_storage(self):
        upload_id = uuid4()
        self.assertEqual(self.upload(upload_id=upload_id).status_code, 201)
        self.assertEqual(self.upload(upload_id=upload_id).status_code, 201)
        self.assertEqual(self.db.store.upload_calls, 1)
        self.assertEqual(len(self.db.tables['ledger_attachments']), 1)
        self.assertEqual(self.upload(body=PNG + b'changed', upload_id=upload_id).status_code, 409)

    def test_storage_failure_cleans_metadata_and_preserves_transaction(self):
        self.db.store.fail_upload = True
        result = self.upload()
        self.assertEqual(result.status_code, 503)
        self.assertNotIn('private-storage-detail', result.text)
        self.assertEqual(len(self.db.tables['transactions']), 1)
        self.assertEqual(self.db.tables['ledger_attachments'], [])

    def test_failed_cleanup_remains_retryable_and_not_downloadable(self):
        self.db.store.fail_upload = True; self.db.store.fail_remove = True
        self.assertEqual(self.upload().status_code, 503)
        row = self.db.tables['ledger_attachments'][0]
        self.assertEqual(row['status'], 'deleting')
        self.assertEqual(self.client.get(f"/ledger/attachments/{row['id']}/content").status_code, 409)
        self.db.store.fail_remove = False
        self.assertEqual(self.client.delete(f"/ledger/attachments/{row['id']}").status_code, 204)
        self.assertEqual(self.db.tables['ledger_attachments'], [])

    def test_delete_removes_original_and_metadata(self):
        row = self.upload().json()
        self.assertEqual(self.client.delete(f"/ledger/attachments/{row['id']}").status_code, 204)
        self.assertEqual(self.db.store.files, {})
        self.assertEqual(self.db.tables['ledger_attachments'], [])

    def test_pending_download_blocked_and_quota_error_is_safe(self):
        result = self.upload().json()
        self.db.tables['ledger_attachments'][0]['status'] = 'pending'
        self.assertEqual(self.client.get(f"/ledger/attachments/{result['id']}/content").status_code, 409)
        query = MagicMock(); exc = RuntimeError('quota detail'); exc.code = 'P0001'
        query.execute.side_effect = exc
        with self.assertRaises(HTTPException) as caught: evidence.execute(query)
        self.assertEqual(caught.exception.status_code, 409)

    def test_membership_purge_removes_files_and_can_retry_on_failure(self):
        self.upload()
        self.db.store.fail_remove = True
        with self.assertRaises(HTTPException): evidence.purge_member_files(MEMBER['id'])
        self.assertEqual(self.db.tables['ledger_attachments'][0]['status'], 'deleting')
        self.db.store.fail_remove = False
        evidence.purge_member_files(MEMBER['id'])
        self.assertEqual(self.db.store.files, {})

    def test_auth_required_and_assets_available(self):
        app.dependency_overrides.clear()
        self.assertEqual(self.upload().status_code, 401)
        for path in ['/assets/evidence.js', '/assets/receipt-ai.js']:
            self.assertEqual(self.client.get(path).status_code, 200)


if __name__ == '__main__': unittest.main()
