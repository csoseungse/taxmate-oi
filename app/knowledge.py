"""공식 공개 자료의 공통 형식과 청킹. 외부 연결 없이 검증할 수 있습니다."""
import hashlib
import re
from datetime import date
from typing import Literal, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EMBEDDING_DIMENSIONS = 768
LAW_TYPES = ["law", "decree", "rule"]
CASE_TYPES = ["consultation", "interpretation", "precedent", "guide"]
SOURCE_LABELS = {
    "law": "법률", "decree": "시행령", "rule": "시행규칙",
    "consultation": "공개 상담사례", "interpretation": "질의회신·해석례",
    "precedent": "판례·결정례", "guide": "공식 안내",
}


def official_url(value: str) -> str:
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    if (parts.scheme != "https" or parts.username or parts.password
            or parts.port not in (None, 443)
            or not any(host == domain or host.endswith("." + domain)
                       for domain in ("law.go.kr", "nts.go.kr", "hometax.go.kr", "scourt.go.kr", "tt.go.kr"))):
        raise ValueError("HTTPS 공식 법령·국세청·법원·조세심판원 원문 URL이 필요합니다.")
    return value


class KnowledgeDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    document_key: str = Field(min_length=1, max_length=240)
    category: str = Field(min_length=1, max_length=100)
    source_type: Literal["law", "decree", "rule", "consultation", "interpretation", "precedent", "guide"]
    source_name: str = Field(min_length=1, max_length=100)
    source_url: str = Field(max_length=2000)
    law_ref: Optional[str] = Field(None, max_length=500)
    title: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=20, max_length=500000)
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    published_on: Optional[date] = None
    retrieved_on: date
    verified: bool = False

    _official_url = field_validator("source_url")(official_url)

    @model_validator(mode="after")
    def check_dates(self):
        if self.effective_to and self.effective_from and self.effective_to < self.effective_from:
            raise ValueError("적용 종료일이 시작일보다 빠릅니다.")
        if self.source_type in LAW_TYPES and not self.effective_from:
            raise ValueError("법령은 시행일이 필요합니다.")
        if self.source_type in CASE_TYPES and not self.published_on:
            raise ValueError("사례·안내는 원문 게시일/회신일이 필요합니다.")
        return self


def chunk_document(document: KnowledgeDocument, size: int = 1600, overlap: int = 180):
    if not 0 <= overlap < size:
        raise ValueError("청크 overlap은 size보다 작아야 합니다.")
    text = document.content.replace("\r\n", "\n").strip()
    # 날짜·출처 변경도 새 버전으로 취급합니다. 수집일만 바뀐 경우에는 재임베딩하지 않습니다.
    metadata = document.model_dump(mode="json", exclude={"retrieved_on", "content"})
    import json
    version = hashlib.sha256((json.dumps(metadata, ensure_ascii=False, sort_keys=True) + text).encode()).hexdigest()
    rows = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = text.rfind("\n", start + size // 2, end)
            if boundary > start:
                end = boundary
        row = document.model_dump(mode="json")
        row.update(content=text[start:end], chunk_index=len(rows), content_hash=version)
        rows.append(row)
        if end == len(text):
            break
        start = max(start + 1, end - overlap)
    return rows


def search_terms(question: str):
    """한국어 형태소 의존성 없이 복합어·실무 표현을 보완합니다."""
    groups = [
        ("식대", "야근", "직원식사", "복리후생비"),
        ("접대비", "기업업무추진비"), ("주유비", "차량", "승용차", "업무용승용차"),
        ("간이과세", "납부면제", "납부의무", "공급대가"),
        ("세금계산서", "적격증빙", "매입세액"),
        ("프리랜서", "사업소득", "원천징수"),
        ("창업", "세액감면", "조세특례"),
    ]
    terms = re.findall(r"[가-힣a-zA-Z0-9]{2,}", question.lower())
    compact = re.sub(r"\s", "", question)
    for group in groups:
        if any(term in compact for term in group):
            terms.extend(group)
    return list(dict.fromkeys(terms))[:24]
