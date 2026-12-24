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

## 📁 프로젝트 폴더 구조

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
- [ ] `docs/rag-data.md` 절차에 따라 공식 자료를 수집·검토하고 `scripts/ingest_tax_law.py --input <JSONL>`로 미리보기 후 `--apply`로 적재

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

# render 주소
https://dashboard.render.com/web/srv-dcl5rj7lot8c73dg6t10

## 회원관리 (ID / PW)

1. 기존 DB는 `sql/members.sql`을 Supabase SQL Editor에서 검토 후 적용합니다. 신규 DB는 `sql/schema.sql`을 적용합니다. 앱에서 스키마를 자동 변경하지 않습니다.
2. 화면의 **회원관리**에서 가입한 뒤 아이디/비밀번호로 로그인합니다. 아이디는 영문 소문자·숫자·밑줄 4~32자, 비밀번호는 10~128자입니다.
3. 관리자로 사용할 계정에만 SQL Editor에서 `update public.users set is_admin = true where username = '선택한_아이디';`를 실행합니다. 공개 가입으로 관리자 권한을 얻을 수 없습니다.
4. 일반 회원은 본인 조회·수정·탈퇴, 관리자는 회원 등록·목록(20명 단위)·조회·수정·삭제를 할 수 있습니다. 관리자 계정 삭제는 차단합니다.

비밀번호는 salt를 사용하는 scrypt 해시로 저장합니다. 로그인 토큰은 서버에 SHA-256 해시로 저장하고 브라우저 sessionStorage에 보관하며 8시간 후 만료됩니다. 로그아웃과 비밀번호 변경 시 세션을 폐기합니다. 운영 환경에서는 HTTPS와 로그인/가입 엔드포인트의 프록시 요청 제한을 설정하세요. 만료된 `member_sessions` 행은 운영 정책에 따라 정리할 수 있습니다.

상담·장부·예상 세액 API는 이제 Bearer 로그인이 필요합니다. 기존 경로와 필드는 유지되지만 전달한 `user_id` 대신 인증된 회원 ID를 사용합니다. 과거 회원의 로그인 정보는 자동 생성하지 않으며 기존 UUID와 데이터는 유지됩니다. 기존 `user_id`가 없는 장부는 회원에게 자동 배정되지 않습니다. 기존 회원에 로그인 정보를 설정하는 별도 이관 작업이 필요합니다.

`GET /auth/me`, `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET/POST /members`, `GET/PUT/DELETE /members/{id}`를 제공합니다. 수정은 프로필 전체 필드와 선택적 비밀번호를 받습니다. 회원 삭제는 기존 FK 설정에 따라 장부·상담·세션도 삭제합니다. RLS와 권한 회수로 익명 DB 직접 접근을 차단하고 서버 service_role 클라이언트를 사용합니다.

외부 DB/AI 호출 없이 검증: `.venv/Scripts/python.exe -m unittest discover -s tests -v`


## 공식 법령·공개 사례 RAG

법률 27종과 각 시행령·시행규칙 전문 수집 도구, 공개 상담·해석례 입력, 의미+키워드 결합 검색, 적용 기준일·후속 대화·원문 인용을 추가했습니다. 공식 API 승인과 원문 적재 전에는 전체 자료를 검색할 수 없습니다. 실제 공식 회신 요약 3건을 `data/public_cases.jsonl`로 제공합니다.

발급·수집 범위·사례 추가·마이그레이션·비용 발생 적재·갱신 방법: [공식 세법·공개 사례 RAG 운영](docs/rag-data.md).


## 부가세 신고 · 홈택스 직접 제출

**부가세 신고** 탭에서 기간별 장부 집계, 준비 내역 저장·자료 확인, CSV/JSON 검토자료 다운로드를 제공합니다. 자료 확인 후 홈택스를 열어 직접 인증·신고서를 작성·최종 제출하고, 돌아와 접수정보를 사용자 기록으로 등록할 수 있습니다. 자동 입력·제출·접수 검증은 제공하지 않습니다.

기존 DB는 `sql/vat_filings.sql`을 검토 후 적용해야 합니다. 설치·사용 흐름·집계의 한계·상태·API는 [부가세 신고 안내](docs/vat-filing.md)를 참고하세요.


## 장부 증빙과 AI 자동 입력·등록

매출·매입 등록에 영수증 사진/PDF 첨부를 추가했습니다. **AI로 입력란 채우기** 또는 **AI로 분석·자동등록**으로 읽은 거래일·상호·금액·공급가액·부가세 등을 사용할 수 있습니다. 불명확한 값은 확인 항목으로 안내하며 같은 파일의 AI 등록 재시도는 중복을 방지합니다. 기존 거래에서도 **증빙 관리**로 사진 미리보기·추가·다운로드·삭제가 가능합니다.

원본은 비공개 Supabase Storage에 저장합니다. 기존 DB는 `sql/ledger_evidence.sql` 적용이 필요하며 AI 분석 버튼은 선택 파일을 OpenAI로 전송하고 유료 호출합니다. [설치·사용·제한 및 검증](docs/ledger-evidence.md)을 참고하세요.
