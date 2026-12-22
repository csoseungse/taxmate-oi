import os
import time
from typing import List, Dict
from dotenv import load_dotenv
from supabase import create_client, Client
from openai import OpenAI

# ==============================================================================
# 1. 환경 변수 및 클라이언트 초기화
# ==============================================================================
# 루트 폴더의 .env 파일에서 API 키와 Supabase 접속 정보를 불러옵니다.
load_dotenv()

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
OPENAI_EMBEDDING_MODEL = (
    os.environ.get("OPENAI_EMBEDDING_MODEL") or "text-embedding-3-small"
)

if not all([SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, OPENAI_API_KEY]):
    raise ValueError(
        "❌ .env 파일에 SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, OPENAI_API_KEY가 모두 설정되어 있는지 확인해 주세요."
    )

# Supabase 및 OpenAI 클라이언트 생성
supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
openai_client = OpenAI(api_key=OPENAI_API_KEY)

TABLE_NAME = "tax_knowledge_vectors"


# ==============================================================================
# 2. 초기 적재용 핵심 세법/경비 처리 샘플 데이터
# (추후 국가법령정보센터 API나 PDF 추출 텍스트로 쉽게 확장 가능)
# ==============================================================================
SAMPLE_TAX_LAWS: List[Dict[str, str]] = [
    {
        "category": "부가가치세",
        "law_ref": "부가가치세법 제69조",
        "title": "간이과세자 부가가치세 납부면제 기준",
        "content": (
            "직전 연도(또는 해당 과세기간)의 공급대가(부가세 포함 매출액) 합계액이 1억 400만 원 미만인 "
            "간이과세자는 부가가치세 납부 의무가 면제됩니다. 단, 납부 의무만 면제될 뿐 신고 의무는 있으므로 "
            "매년 1월 25일까지 부가가치세 확정신고는 반드시 완료해야 합니다."
        ),
    },
    {
        "category": "경비처리",
        "law_ref": "부가가치세법 제39조 제1항 제4호·제5호",
        "title": "사업용 신용카드 매입세액 불공제 항목",
        "content": (
            "사업용 카드로 결제했더라도 아래 항목은 부가가치세 매입세액 공제가 불가능합니다. "
            "1) 접대비(기업업무추진비) 및 이와 유사한 비용, "
            "2) 비영업용 소형승용차(1,000cc 초과, 8인승 이하)의 구입·임차·유지비(주유비, 수리비, 주차비 등), "
            "3) 간이과세자(세금계산서 발급 불가) 및 면세사업자로부터 발급받은 영수증, "
            "4) 사업과 직접 관련 없는 개인적 용도의 지출."
        ),
    },
    {
        "category": "경비처리",
        "law_ref": "부가가치세법 제38조 및 국세청 예규",
        "title": "직원 식대(복리후생비) 및 대표자 식대 처리 기준",
        "content": (
            "직원을 위해 지출한 점심·저녁·야근 식대(복리후생비)는 일반과세자 음식점에서 사업용 신용카드나 "
            "지출증빙용 현금영수증으로 결제한 경우 부가가치세 매입세액 공제와 종합소득세 필요경비 인정이 모두 가능합니다. "
            "반면 직원 없는 1인 개인사업자 본인의 식대는 부가가치세 매입세액 공제가 불가능합니다."
        ),
    },
    {
        "category": "부가가치세",
        "law_ref": "부가가치세법 제46조",
        "title": "신용카드 매출전표 등 발행세액공제",
        "content": (
            "부가가치세가 과세되는 재화나 용역을 공급하고 신용카드 매출전표나 현금영수증을 발행한 "
            "개인사업자(직전 연도 공급가액 10억 원 이하)는 발행금액의 1.3%(연간 1,000만 원 한도)를 "
            "부가가치세 납부세액에서 공제받을 수 있습니다."
        ),
    },
    {
        "category": "종합소득세",
        "law_ref": "소득세법 제160조의2",
        "title": "경비의 지출증명 서류 수취 및 보관",
        "content": (
            "사업자가 사업과 관련하여 3만 원을 초과하는 재화 또는 용역을 공급받고 대가를 지급하는 경우에는 "
            "세금계산서, 계산서, 신용카드 매출전표, 현금영수증 등 적격증빙을 받아 5년간 보관해야 합니다. "
            "미수취 시 증빙불비가산세(지출 금액의 2%)가 부과될 수 있습니다."
        ),
    },
]


# ==============================================================================
# 3. 텍스트 -> 768차원 벡터(Embedding) 변환 함수
# ==============================================================================
def get_embedding(text: str) -> List[float]:
    """OpenAI 임베딩 API로 텍스트를 768차원 숫자 배열로 변환합니다."""
    response = openai_client.embeddings.create(
        model=OPENAI_EMBEDDING_MODEL,
        input=text,
        dimensions=768,
    )
    return response.data[0].embedding


# ==============================================================================
# 4. Supabase tax_knowledge_vectors 테이블에 일괄 적재
# ==============================================================================
def ingest_tax_knowledge(docs: List[Dict[str, str]]) -> None:
    """세법 문서 목록을 임베딩하여 Supabase 벡터 테이블에 저장합니다."""
    print(f"🚀 총 {len(docs)}건의 세법 문서 벡터화 및 적재를 시작합니다...\n")

    for idx, doc in enumerate(docs, start=1):
        try:
            # 검색 정확도를 높이기 위해 카테고리, 조문번호, 제목, 본문을 하나로 합쳐 임베딩
            text_for_embedding = f"[{doc['category']}] {doc['law_ref']} - {doc['title']}\n{doc['content']}"
            embedding_vector = get_embedding(text_for_embedding)

            row = {
                "category": doc["category"],
                "law_ref": doc["law_ref"],
                "title": doc["title"],
                "content": doc["content"],
                "embedding": embedding_vector,
            }

            supabase.table(TABLE_NAME).insert(row).execute()
            print(f"  ✅ [{idx}/{len(docs)}] 저장 완료: {doc['law_ref']} ({doc['title']})")

            # API 호출 제한(Rate Limit) 방지를 위한 짧은 대기
            time.sleep(0.3)

        except Exception as e:
            print(f"  ❌ [{idx}/{len(docs)}] 저장 실패 ({doc['title']}): {e}")

    print("\n🎉 모든 세법 데이터 적재 작업이 완료되었습니다!")


if __name__ == "__main__":
    ingest_tax_knowledge(SAMPLE_TAX_LAWS)