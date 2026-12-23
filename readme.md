# 🧾 소상공인 AI 세무 상담·신고 앱 (TaxMate AI)

소상공인의 복잡한 세금 문제를 AI(RAG)로 쉽게 상담해 주고, 매출·매입 간편 장부와 예상 세액 계산을 통해 셀프 세금 신고를 돕는 웹·모바일 앱 프로젝트입니다.

> **⚠️ 법적 안내 (Disclaimer)**
> 본 서비스의 AI 상담 답변 및 예상 세액 계산 결과는 **참고용**이며, 법적 효력을 갖는 세무 대리가 아닙니다. 최종 세금 신고 및 판단은 국세청(홈택스) 기준 또는 전문 세무사의 검토를 따릅니다.

---

## 🛠️ 기술 스택

| 영역 | 기술 | 역할 |
| :--- | :--- | :--- |
| **Backend** | Python, FastAPI, Uvicorn | API 서버 및 비즈니스 로직 |
| **Database** | Supabase (PostgreSQL + `pgvector`) | 장부/회원 데이터 저장 및 세법 벡터 DB |
| **AI Engine** | OpenAI API (`gpt-4o-mini`, `text-embedding-3-small`) | 세법 문서 임베딩 및 근거 기반(RAG) 답변 생성 |
| **Deployment** | Render | FastAPI 백엔드 서버 24시간 클라우드 호스팅 |
| **Frontend** | HTML/CSS (Tailwind) 또는 React + Capacitor | 웹 대시보드 및 모바일 앱 패키징 |

---

## 📁 권장 프로젝트 폴더 구조

```text
taxmate-ai/
├── README.md                 # 프로젝트 안내 및 실행 가이드 (현재 파일)
├── requirements.txt          # 파이썬 패키지 목록
├── .env                      # API 키 및 Supabase 접속 정보 (Git 업로드 금지!)
├── .env.example              # 환경 변수 예시 파일
├── sql/
│   └── schema.sql            # Supabase 테이블 및 pgvector 생성 SQL
├── scripts/
│   └── ingest_tax_law.py     # 세법 문서 벡터화 및 DB 적재 스크립트
├── app/
│   ├── main.py               # FastAPI 서버 실행 파일
│   ├── models.py             # Pydantic 요청/응답 데이터 모델
│   ├── db.py                 # Supabase 클라이언트 연결
│   └── rag.py                # 세법 벡터 검색 및 OpenAI 답변 로직
└── frontend/
    └── index.html            # 사용자 화면 (채팅, 장부, 세액 계산)
```

---

## 🗄️ 데이터베이스 테이블 구조

`sql/schema.sql`에 정의된 Supabase 테이블과 관계입니다.

```mermaid
erDiagram
    users {
        uuid id PK
        text email UK
        text business_name
        text business_number
        text tax_type
        text industry_category
        timestamptz created_at
        timestamptz updated_at
    }

    transactions {
        bigint id PK
        uuid user_id FK
        date tx_date
        text tx_type
        text vendor_name
        text category
        integer supply_amount
        integer vat_amount
        integer total_amount
        text payment_method
        boolean is_deductible
        text memo
        timestamptz created_at
    }

    tax_knowledge_vectors {
        bigint id PK
        text category
        text law_ref
        text title
        text content
        vector_768 embedding
        timestamptz created_at
    }

    chat_logs {
        bigint id PK
        uuid user_id FK
        text question
        text answer
        jsonb references_used
        timestamptz created_at
    }

    users ||--o{ transactions : records
    users ||--o{ chat_logs : asks
```

| 테이블 | 용도 | 주요 컬럼 |
| :--- | :--- | :--- |
| `users` | 회원 및 사업장 정보 | `id` (PK), `email` (고유), `business_name`, `tax_type` |
| `transactions` | 매출·매입 장부 | `id` (PK), `user_id` (FK), `tx_date`, `tx_type`, `supply_amount`, `vat_amount`, `total_amount`, `is_deductible` |
| `tax_knowledge_vectors` | RAG 세법 지식 및 임베딩 | `id` (PK), `category`, `law_ref`, `title`, `content`, `embedding` (`vector(768)`) |
| `chat_logs` | AI 세무 상담 기록 | `id` (PK), `user_id` (FK), `question`, `answer`, `references_used` |

`transactions.user_id`와 `chat_logs.user_id`는 `users.id`를 참조하며, 회원 삭제 시 관련 장부와 상담 기록도 함께 삭제됩니다. 세법 벡터 검색은 테이블이 아닌 `match_tax_knowledge` 데이터베이스 함수(RPC)를 사용합니다.

---

## 🚀 단계별 개발 체크리스트

### 1단계: 프로젝트 환경 설정
- [ ] 프로젝트 폴더 생성 및 가상환경 활성화
  ```bash
  mkdir taxmate-ai && cd taxmate-ai
  python -m venv venv
  # Windows
  venv\Scripts\activate
  # macOS / Linux
  source venv/bin/activate
  ```
- [ ] 필수 패키지 설치 및 `requirements.txt` 생성
  ```bash
  pip install fastapi uvicorn supabase openai python-dotenv pydantic
  pip freeze > requirements.txt
  ```
- [ ] 루트 폴더에 `.env` 파일 생성 후 아래 값 입력
  ```env
  SUPABASE_URL="https://당신의프로젝트ID.supabase.co"
  SUPABASE_SERVICE_ROLE_KEY="당신의_SUPABASE_SERVICE_ROLE_KEY"
  OPENAI_API_KEY="당신의_OPENAI_API_KEY"
  ```

---

### 2단계: 데이터베이스 세팅 (Supabase)
- [ ] Supabase 대시보드에서 새 프로젝트 생성
- [ ] **SQL Editor**에서 아래 핵심 테이블 생성 SQL 실행
  - `users`: 회원 및 사업자 유형(간이/일반/면세) 정보
  - `transactions`: 매출·매입 간편 장부 (`is_deductible` 공제 여부 포함)
  - `tax_knowledge_vectors`: `pgvector` 확장 기능 활성화 후 768차원 세법 벡터 테이블 생성
  - `chat_logs`: AI 세무 상담 질문/답변 기록
- [ ] 개발 테스트 중에는 RLS(행 수준 보안)를 잠시 비활성화(`Disable RLS`)하고, **배포 전 반드시 다시 활성화(`Enable RLS`)**

---

### 3단계: 세법 데이터 벡터화 (RAG 준비)
- [ ] 국세청 부가가치세·종합소득세 가이드 또는 국가법령정보센터 조문 확보
- [ ] 조항(`제OO조`) 단위로 텍스트 쪼개기 (Chunking)
- [ ] `scripts/ingest_tax_law.py` 실행하여 OpenAI 임베딩(`text-embedding-3-small`, 768차원) 변환 후 `tax_knowledge_vectors` 테이블에 저장

---

### 4단계: FastAPI 백엔드 서버 개발 및 테스트
- [ ] `app/main.py`에 핵심 API 엔드포인트 구현
  - `GET /health` : 서버 상태 확인
  - `POST /tax/ask` : AI 세무 상담 (질문 벡터화 → 유사 세법 검색 → OpenAI 답변)
  - `POST /ledger/create` : 매출/매입 내역 등록
  - `GET /ledger/list` : 장부 목록 조회
  - `GET /tax/estimate` : 예상 부가가치세 / 종합소득세 계산 결과 반환
- [ ] 로컬 서버 실행
  ```bash
  uvicorn app.main:app --reload
  ```
- [ ] 브라우저에서 **Swagger UI**(`http://127.0.0.1:8000/docs`) 접속하여 각 API 테스트 완료

---

### 5단계: Render 클라우드 배포
- [ ] GitHub 저장소에 코드 푸시 (`.env` 파일은 반드시 `.gitignore`에 추가하여 제외)
- [ ] [Render](https://render.com)에서 **New > Web Service** 선택 후 GitHub 저장소 연결
- [ ] 설정 입력:
  - **Build Command:** `pip install -r requirements.txt`
  - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- [ ] Render의 **Environment** 탭에 `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `OPENAI_API_KEY` 등록
- [ ] 배포 완료 후 `https://내서버주소.onrender.com/docs` 접속 확인

---

### 6단계: 프론트엔드 화면 개발 및 모바일 앱(선택)
- [ ] **홈 대시보드:** 이번 달 매출·매입 요약 및 세금 신고 일정 안내
- [ ] **AI 세무 상담 채팅창:** 질문 입력 및 답변·근거 조문 카드 표시
- [ ] **간편 장부 & 신고 요약표:** 홈택스에 그대로 따라 적을 수 있는 요약 리포트
- [ ] (선택) Capacitor로 감싸 안드로이드 앱(APK/AAB) 빌드

---

## 🔒 운영 배포 전 보안 체크리스트
- [ ] `.env` 파일이 GitHub에 올라가지 않았는지 확인
- [ ] Supabase 모든 테이블의 **RLS(Row Level Security) 활성화** 및 본인 데이터만 접근 가능한 정책(Policy) 적용
- [ ] AI 상담 화면에 면책 조항(참고용 안내) 상시 노출


## git hub 주소
- https://github.com/csoseungse/taxmate-oi.git