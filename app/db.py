import os
from dotenv import load_dotenv
from supabase import create_client, Client
from openai import OpenAI

# ==============================================================================
# 환경 변수 로드 및 공통 클라이언트 초기화
# ==============================================================================
load_dotenv()

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL") or "gpt-4o-mini"
OPENAI_EMBEDDING_MODEL = (
    os.environ.get("OPENAI_EMBEDDING_MODEL") or "text-embedding-3-small"
)

if not all([SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, OPENAI_API_KEY]):
    raise ValueError(
        "❌ .env 파일에 SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, OPENAI_API_KEY가 모두 설정되어 있는지 확인해 주세요."
    )

# 다른 파일(rag.py, main.py)에서 import 하여 재사용할 싱글톤 클라이언트
supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
openai_client = OpenAI(api_key=OPENAI_API_KEY)