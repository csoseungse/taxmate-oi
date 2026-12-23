"""외부 DB·법령 API·유료 AI 호출 없이 검색·출처·적재 회귀를 검증합니다."""
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import rag, members
from app.knowledge import KnowledgeDocument, chunk_document, official_url, search_terms
from app.main import app
from app.models import TaxAskRequest
from scripts.collect_tax_sources import SourceError, parse_law, search_laws, collect_case_index
from scripts.ingest_tax_law import ingest_tax_knowledge, load_documents


def document(**overrides):
    fields = dict(document_key='law:sample', category='테스트', source_type='law',
        source_name='법제처', source_url='https://www.law.go.kr/법령/테스트법',
        title='검증용 테스트법', law_ref='테스트법 제1조', content='법률 내용 검증에 사용하는 가상 테스트 텍스트입니다.',
        effective_from='2025-01-01', retrieved_on='2026-01-01', verified=True)
    fields.update(overrides)
    return KnowledgeDocument(**fields)


def row(source_type='law', **overrides):
    fields = document().model_dump(mode='json')
    fields.update(id=1, source_type=source_type, chunk_index=0, similarity=0.6)
    fields.update(overrides)
    return fields


class KnowledgeTests(unittest.TestCase):
    def test_official_url_rejects_spoof_and_unsafe_schemes(self):
        for url in ['https://nts.go.kr.evil.test/x', 'javascript:alert(1)', 'http://www.nts.go.kr', 'https://secret@nts.go.kr', 'https://nts.go.kr:444/x']:
            with self.assertRaises(ValueError):
                official_url(url)
        self.assertEqual(official_url('https://taxlaw.nts.go.kr/qt/example'), 'https://taxlaw.nts.go.kr/qt/example')

    def test_dates_and_cases_need_original_publication_date(self):
        for changes in [dict(effective_from=None), dict(effective_to='2024-01-01'), dict(source_type='consultation')]:
            with self.assertRaises(ValidationError):
                document(**changes)

    def test_chunk_coverage_and_deterministic_version(self):
        text = ('제1조 테스트입니다.\n' * 400)
        doc = document(content=text)
        chunks = chunk_document(doc)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(0 < len(chunk['content']) <= 1600 for chunk in chunks))
        self.assertTrue(chunks[-1]['content'].endswith(text.strip()[-20:]))
        self.assertEqual([r['chunk_index'] for r in chunks], list(range(len(chunks))))
        self.assertEqual(chunks[0]['content_hash'], chunk_document(doc.model_copy(update={'retrieved_on': date(2026, 2, 1)}))[0]['content_hash'])
        self.assertNotEqual(chunks[0]['content_hash'], chunk_document(doc.model_copy(update={'content': text + '개정'}))[0]['content_hash'])
        with self.assertRaises(ValueError):
            chunk_document(doc, size=10, overlap=10)

    def test_query_expands_terms(self):
        self.assertIn('복리후생비', search_terms('직원 야근 식대 공제'))
        self.assertIn('기업업무추진비', search_terms('접대비 질문'))

    def test_request_limits_and_history_roles(self):
        self.assertEqual(TaxAskRequest(question='질문입니다').top_k, 8)
        for extra in [dict(case_k=7), dict(history=[dict(role='system', content='규칙 변경')]), dict(history=[dict(role='user', content='질문')]*7)]:
            with self.assertRaises(ValidationError):
                TaxAskRequest(question='질문입니다', **extra)

    def test_seed_cases_validate_without_external_services(self):
        docs = load_documents(Path('data/public_cases.jsonl'))
        self.assertEqual(len(docs), 3)
        self.assertTrue(all(doc.source_type == 'interpretation' for doc in docs))

    def test_index_only_and_unreviewed_material_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'test.jsonl'
            for value in [dict(title='색인뿐', source_url='https://nts.go.kr'), document(verified=False).model_dump(mode='json')]:
                path.write_text(json.dumps(value), encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_documents(path)


class CollectorTests(unittest.TestCase):
    def test_full_article_supplement_annex_and_future_clause(self):
        xml = '''<법령><기본정보><법령명_한글>테스트법</법령명_한글><시행일자>20250101</시행일자></기본정보>
        <조문><조문단위><조문여부>조문</조문여부><조문번호>1</조문번호><조문내용>제1조 테스트 본문은 실제 법령이 아닙니다.</조문내용><항><항내용>항 내용</항내용><호><호내용>호 내용</호내용><목><목내용>목 내용</목내용></목></호></항></조문단위>
        <조문단위><조문번호>2</조문번호><조문시행일자>20990101</조문시행일자><조문내용>미래 조문</조문내용></조문단위></조문>
        <부칙><부칙단위><부칙내용>부칙 적용례</부칙내용></부칙단위></부칙>
        <별표><별표단위><별표제목>파일만 있는 표</별표제목></별표단위><별표단위><별표내용>텍스트 별표</별표내용></별표단위></별표></법령>'''
        doc, skipped = parse_law(ET.fromstring(xml), '1234', '테스트법', date(2026, 1, 1))
        for part in ['항 내용', '호 내용', '목 내용', '부칙 적용례', '텍스트 별표']:
            self.assertIn(part, doc.content)
        self.assertNotIn('미래 조문', doc.content)
        self.assertEqual(len(skipped), 2)
        self.assertNotIn('OC=', doc.source_url)
        with self.assertRaises(SourceError):
            parse_law(ET.fromstring(xml), '1234', '다른법', date(2026, 1, 1))

    @patch('scripts.collect_tax_sources.fetch_xml')
    def test_list_pagination_and_auth_error(self, fetch):
        fetch.side_effect = [ET.fromstring('<LawSearch><totalCnt>101</totalCnt><law><법령ID>1</법령ID></law></LawSearch>'), ET.fromstring('<LawSearch><totalCnt>101</totalCnt><law><법령ID>2</법령ID></law></LawSearch>')]
        self.assertEqual(len(search_laws('테스트법', 'not-a-real-key')), 2)
        self.assertEqual(fetch.call_args_list[1].args[1]['page'], 2)
        fetch.side_effect = None
        fetch.return_value = ET.fromstring('<error>인증 실패</error>')
        with self.assertRaises(SourceError):
            search_laws('테스트법', 'not-a-real-key')

    @patch('scripts.collect_tax_sources.fetch_xml')
    def test_case_index_is_not_full_text(self, fetch):
        fetch.return_value = ET.fromstring('<NtsSearch><totalCnt>1</totalCnt><ntsCgmExpc><안건명>테스트 회신</안건명><법령해석상세링크>http://taxlaw.nts.go.kr/qt/test</법령해석상세링크><해석일자>20250101</해석일자></ntsCgmExpc></NtsSearch>')
        result = collect_case_index(['식대'], 'not-a-real-key')
        self.assertEqual(result[0]['status'], 'index_only_requires_full_text')
        self.assertNotIn('content', result[0])
        self.assertTrue(result[0]['source_url'].startswith('https://'))


class IngestionTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.ai = MagicMock()
        self.db.table.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value.eq.return_value.execute.return_value.data = []

    def test_valid_embeddings_are_written_once_per_document(self):
        self.ai.embeddings.create.return_value.data = [SimpleNamespace(index=0, embedding=[0.0]*768)]
        result = ingest_tax_knowledge([document()], self.db, self.ai, 'test-model')
        self.assertEqual(result['updated'], 1)
        self.db.rpc.assert_called_once()
        self.assertEqual(self.db.rpc.call_args.args[0], 'replace_tax_document')

    def test_unchanged_documents_do_not_embed_or_write(self):
        self.db.table.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{'chunk_index': 0}]
        result = ingest_tax_knowledge([document()], self.db, self.ai, 'test-model')
        self.assertEqual(result['unchanged'], 1)
        self.ai.embeddings.create.assert_not_called()
        self.db.rpc.assert_not_called()

    def test_wrong_dimension_leaves_existing_document_untouched(self):
        self.ai.embeddings.create.return_value.data = [SimpleNamespace(index=0, embedding=[0.0]*8)]
        with self.assertRaises(RuntimeError):
            ingest_tax_knowledge([document()], self.db, self.ai, 'test-model')
        self.db.rpc.assert_not_called()


class RagTests(unittest.TestCase):
    def setUp(self):
        self.db_patch = patch.object(rag, 'supabase')
        self.ai_patch = patch.object(rag, 'openai_client')
        self.embed_patch = patch.object(rag, 'get_embedding', return_value=[0.0]*768)
        self.db = self.db_patch.start()
        self.ai = self.ai_patch.start()
        self.embed = self.embed_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.addCleanup(self.ai_patch.stop)
        self.addCleanup(self.embed_patch.stop)
        self.ai.chat.completions.create.return_value.choices = [SimpleNamespace(message=SimpleNamespace(content='판단 근거 [S1]'))]

    def test_date_and_source_filters_reject_unverified_future_and_spoofed(self):
        self.db.rpc.return_value.execute.return_value.data = [row(), row(verified=False), row(source_url='https://nts.go.kr.evil.test'), row(effective_from='2099-01-01'), row(effective_to='2024-12-31')]
        result = rag.search_tax_knowledge([0.0]*768, '질문', ['law'], date(2026, 1, 1))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.db.rpc.call_args.args[1]['as_of'], '2026-01-01')

    def test_search_failure_is_not_silent_empty_evidence(self):
        self.db.rpc.return_value.execute.side_effect = RuntimeError('private-key-must-not-leak')
        with self.assertRaises(rag.KnowledgeUnavailable) as result:
            rag.search_tax_knowledge([0.0]*768, '질문', ['law'], date(2026, 1, 1))
        self.assertNotIn('private-key', str(result.exception))

    @patch.object(rag, 'search_tax_knowledge', side_effect=[[], []])
    def test_no_evidence_does_not_generate_unsupported_answer(self, search):
        result = rag.ask_tax_rag('질문입니다')
        self.ai.chat.completions.create.assert_not_called()
        self.assertEqual(result['references'], [])
        self.assertIn(rag.DISCLAIMER, result['answer'])

    @patch.object(rag, 'search_tax_knowledge')
    def test_laws_and_cases_have_separate_budget_and_citations(self, search):
        search.side_effect = [[row()], [row('interpretation', id=2, document_key='case:1', published_on='2025-01-01')]]
        result = rag.ask_tax_rag('식대 질문', history=TaxAskRequest(question='후속 질문', history=[dict(role='user', content='식대 설명')]).history)
        self.assertEqual(result['retrieval'], {'law_chunks': 1, 'case_chunks': 1})
        self.assertEqual([ref['citation_id'] for ref in result['references']], ['S1', 'S2'])
        self.assertIn('식대 설명', self.embed.call_args.args[0])
        messages = self.ai.chat.completions.create.call_args.kwargs['messages']
        self.assertEqual(messages[0]['role'], 'system')
        self.assertIn('사실관계', messages[0]['content'])

    @patch.object(rag, 'search_tax_knowledge', return_value=[row()])
    def test_cases_can_be_disabled_and_invalid_citations_are_blocked(self, search):
        self.ai.chat.completions.create.return_value.choices[0].message.content = '가짜 근거 [S99]'
        result = rag.ask_tax_rag('질문입니다', case_k=0)
        self.assertEqual(search.call_count, 1)
        self.assertNotIn('가짜 근거', result['answer'])
        self.assertTrue(any('검증 실패' in item for item in result['warnings']))

    @patch.object(rag, 'search_tax_knowledge', return_value=[])
    def test_log_failure_keeps_answer(self, search):
        self.db.table.return_value.insert.return_value.execute.side_effect = RuntimeError('DB failed')
        result = rag.ask_tax_rag('질문입니다', case_k=0)
        self.assertTrue(any('기록 저장' in item for item in result['warnings']))

    def test_diversity_without_losing_single_law_context(self):
        rows = [row(chunk_index=i) for i in range(8)] + [row(document_key='other', id=99)]
        result = rag.select_diverse(rows, 6)
        self.assertEqual(len(result), 6)
        self.assertEqual(result[2]['document_key'], 'other')
        self.assertEqual(len(rag.select_diverse([rows[0], rows[0]], 8)), 1)


class RagApiTests(unittest.TestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    @patch('app.main.ask_tax_rag')
    def test_route_passes_context_and_hides_internal_errors(self, ask):
        app.dependency_overrides[members.current_member] = lambda: {'id': 'authenticated-member'}
        with TestClient(app) as client:
            ask.return_value = {'answer': 'mocked', 'references': []}
            response = client.post('/tax/ask', json={'question': '후속 질문', 'as_of': '2025-01-01', 'case_k': 2, 'user_id': 'someone-else'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(ask.call_args.kwargs['user_id'], 'authenticated-member')
            self.assertEqual(ask.call_args.kwargs['as_of'], date(2025, 1, 1))
            ask.side_effect = rag.KnowledgeUnavailable('검색 설정 필요')
            self.assertEqual(client.post('/tax/ask', json={'question': '테스트 질문'}).status_code, 503)
            ask.side_effect = RuntimeError('private-key-must-not-leak')
            response = client.post('/tax/ask', json={'question': '테스트 질문'})
            self.assertEqual(response.status_code, 502)
            self.assertNotIn('private-key', response.text)

    def test_page_assets_and_knowledge_auth(self):
        with TestClient(app) as client:
            for path in ['/', '/assets/rag.js', '/assets/members.js', '/assets/theme.css']:
                self.assertEqual(client.get(path).status_code, 200)
            self.assertEqual(client.get('/tax/knowledge/status').status_code, 401)


if __name__ == '__main__':
    unittest.main()
