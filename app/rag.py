from typing import List, Dict, Any, Optional
from app.db import (
    OPENAI_EMBEDDING_MODEL,
    OPENAI_MODEL,
    openai_client,
    supabase,
)


# ==============================================================================
# 1. 텍스트 -> 768차원 벡터(Embedding) 변환
# ==============================================================================
def get_embedding(text: str) -> List[float]:
    """텍스트를 OpenAI 임베딩 모델로 768차원 벡터로 변환합니다."""
    response = openai_client.embeddings.create(
        model=OPENAI_EMBEDDING_MODEL,
        input=text,
        dimensions=768,
    )
    return response.data[0].embedding


# ==============================================================================
# 2. Supabase 벡터 유사도 검색 (Retrieval)
# ==============================================================================
def search_tax_knowledge(
    query_vector: List[float],
    match_threshold: float = 0.3,
    match_count: int = 3,
) -> List[Dict[str, Any]]:
    """질문 벡터와 코사인 유사도가 가장 가까운 세법 조문을 Supabase에서 검색합니다."""
    rpc_res = supabase.rpc(
        "match_tax_knowledge",
        {
            "query_embedding": query_vector,
            "match_threshold": match_threshold,
            "match_count": match_count,
        },
    ).execute()
    return rpc_res.data or []


# ==============================================================================
# 3. 근거 기반 AI 답변 생성 및 상담 로그 저장 (Augmented Generation)
# ==============================================================================
def ask_tax_rag(
    question: str,
    user_id: Optional[str] = None,
    top_k: int = 3,
) -> Dict[str, Any]:
    """
    사장님 질문을 벡터화 -> 세법 조문 검색 -> OpenAI 답변 생성 -> chat_logs 저장까지
    전체 RAG 파이프라인을 실행합니다.
    """
    # Step 1: 질문 벡터 변환
    query_vector = get_embedding(question)

    # Step 2: 유사 세법 조문 검색
    matched_docs = search_tax_knowledge(query_vector, match_count=top_k)

    # Step 3: 검색된 조문을 참고 자료 텍스트로 구성
    if matched_docs:
        context_text = "\n\n".join(
            [
                f"[{doc.get('law_ref', '세법 근거')} - {doc.get('title')}]\n{doc.get('content')}"
                for doc in matched_docs
            ]
        )
    else:
        context_text = "관련된 내부 세법 참고자료가 없습니다."

    # Step 4: 환각(거짓말) 방지 프롬프트 작성 및 OpenAI 답변 생성
    prompt = f"""
당신은 소상공인을 돕는 친절하고 정확한 'AI 세무 도우미(TaxMate AI)'입니다.
반드시 아래 제공된 [참고 세법 자료]만을 근거로 사장님의 질문에 이해하기 쉽게 답변해 주세요.
답변할 때는 근거가 된 법령 조문(예: 부가가치세법 제39조)을 명시해 주세요.
만약 [참고 세법 자료]에 답이 없다면 추측하지 말고 "제공된 세법 가이드에 해당 내용이 없어 전문 세무사 상담 연결을 권장합니다."라고 정직하게 안내하세요.
답변 마지막에는 "※ 본 답변은 참고용이며 최종 신고·판단은 국세청 또는 전문 세무사의 검토를 따릅니다."라는 문구를 덧붙여 주세요.

[참고 세법 자료]
{context_text}

[사장님 질문]
{question}
"""
    ai_res = openai_client.chat.completions.create(
        model=OPENAI_MODEL,
        messages=[{"role": "user", "content": prompt}],
    )
    answer = ai_res.choices[0].message.content
    if answer is None:
        raise RuntimeError("OpenAI가 답변을 반환하지 않았습니다.")

    # Step 5: 참고 조문 메타데이터 정리 및 chat_logs 테이블 저장
    refs_used = [
        {
            "law_ref": doc.get("law_ref"),
            "title": doc.get("title"),
            "similarity": round(doc.get("similarity", 0), 4),
        }
        for doc in matched_docs
    ]

    log_row: Dict[str, Any] = {
        "question": question,
        "answer": answer,
        "references_used": refs_used,
    }
    if user_id:
        log_row["user_id"] = user_id

    supabase.table("chat_logs").insert(log_row).execute()

    return {
        "question": question,
        "answer": answer,
        "references": refs_used,
    }