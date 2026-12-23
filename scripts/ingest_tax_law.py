"""공식 세법·공개 사례 JSONL 검증 및 적재. 기본 동작은 무료 미리보기입니다."""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.knowledge import EMBEDDING_DIMENSIONS, KnowledgeDocument, chunk_document


def load_documents(path):
    documents, keys = [], set()
    for number, line in enumerate(Path(path).read_text(encoding='utf-8-sig').splitlines(), 1):
        if not line.strip():
            continue
        try:
            doc = KnowledgeDocument.model_validate_json(line)
        except ValueError:
            raise ValueError(f'{path.name}:{number}: 문서 형식·공식 출처·날짜를 확인하세요. docs/rag-data.md 참고') from None
        if not doc.verified:
            raise ValueError(f'{path.name}:{number}: 검토되지 않은 자료입니다. 원문과 개인정보 제거 여부를 확인하세요.')
        if doc.document_key in keys:
            raise ValueError(f'{path.name}:{number}: document_key 중복입니다.')
        keys.add(doc.document_key)
        documents.append(doc)
    if not documents:
        raise ValueError('적재할 문서가 없습니다.')
    return documents


def ingest_tax_knowledge(docs, db, ai, embedding_model):
    counts = Counter()
    for doc in docs:
        rows = chunk_document(doc)
        current = db.table('tax_knowledge_vectors').select('chunk_index').eq('document_key', doc.document_key).eq('content_hash', rows[0]['content_hash']).eq('embedding_model', embedding_model).eq('is_active', True).execute().data or []
        if {r['chunk_index'] for r in current} == set(range(len(rows))):
            counts['unchanged'] += 1
            continue
        # 문서 전체를 먼저 임베딩하고, 모두 성공했을 때 원자적으로 교체합니다.
        for offset in range(0, len(rows), 32):
            batch = rows[offset:offset + 32]
            response = ai.embeddings.create(model=embedding_model, dimensions=EMBEDDING_DIMENSIONS,
                input=[f"[{r['source_type']}] {r['category']} {r.get('law_ref') or ''} {r['title']}\n{r['content']}" for r in batch])
            ordered = sorted(response.data, key=lambda item: item.index)
            if len(ordered) != len(batch) or [item.index for item in ordered] != list(range(len(batch))):
                raise RuntimeError('임베딩 응답 수·순서가 일치하지 않아 문서를 저장하지 않았습니다.')
            for row, result in zip(batch, ordered):
                if len(result.embedding) != EMBEDDING_DIMENSIONS:
                    raise RuntimeError('임베딩 차원이 768이 아니므로 문서를 저장하지 않았습니다.')
                row.update(embedding=result.embedding, embedding_model=embedding_model)
        db.rpc('replace_tax_document', {'p_rows': rows}).execute()
        counts['updated'] += 1
        counts['chunks'] += len(rows)
        print(f'저장 완료: {doc.document_key} ({len(rows)}개 청크)')
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path, help='공식 문서 JSONL')
    parser.add_argument('--apply', action='store_true', help='유료 임베딩 생성 및 DB 쓰기 실행')
    args = parser.parse_args()
    try:
        docs = load_documents(args.input)
    except (OSError, ValueError) as exc:
        print(f'검증 실패: {exc}', file=sys.stderr)
        return 1
    counts = Counter(doc.source_type for doc in docs)
    chunks = sum(len(chunk_document(doc)) for doc in docs)
    print(f'검증 완료: {len(docs)}문서, {chunks}청크, 768차원. 유형: {dict(counts)}')
    if not args.apply:
        print('미리보기만 수행했습니다. 임베딩 호출·DB 접근 없음. 실행하려면 검토 후 --apply를 추가하세요.')
        return 0
    try:
        from app.db import OPENAI_EMBEDDING_MODEL, openai_client, supabase
        result = ingest_tax_knowledge(docs, supabase, openai_client, OPENAI_EMBEDDING_MODEL)
    except Exception:
        print('적재 중단: API/DB 연결·스키마·모델 설정을 확인하세요. 실패 문서의 이전 버전은 유지되며 재실행할 수 있습니다.', file=sys.stderr)
        return 1
    print(f'완료: {dict(result)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
