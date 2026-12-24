`옵션 A: [정서·기억 중심형] AI 추억 회고록 & 음성 편지 아카이브`의 **README.md** 파일 내용입니다. 아래 내용을 복사해 프로젝트 루트 폴더에 `README.md`로 저장하여 사용하시면 됩니다.

```markdown
# 세상의 마지막 편지 (옵션 A: AI 추억 회고록 & 음성 편지 아카이브)

> **"말로 들려주면 한 편의 인생 책과 따뜻한 목소리 편지가 됩니다."**

독거노인, 1인 가구, 중증·시한부 환자가 복잡한 타이핑 없이 **음성 대화만으로 자신의 인생 이야기와 남기고 싶은 말**을 기록하고, AI가 이를 다듬어 **디지털 회고록과 수신인별 마지막 편지**로 완성해 주는 사회공헌 AI 웹 서비스(MVP)입니다.

---

## 주요 기능 (MVP)

1. **AI 인터뷰어 (음성/텍스트 대화 기록)**
   - AI가 "가장 행복했던 여행지는 어디인가요?", "가족에게 꼭 해주고 싶은 한마디는 무엇인가요?" 같은 질문을 건넵니다.
   - 브라우저 내장 음성 인식(Web Speech API) 또는 텍스트로 답변하면 원본 내용이 자동 저장됩니다.
2. **자동 회고록 에디터 (스토리텔링 생성)**
   - 구어체로 녹음·입력된 대화 조각들을 Gemini API가 하나의 따뜻한 에세이(챕터별 회고록)로 윤문해 줍니다.
   - 추억 사진 1장을 함께 업로드해 카드 형태로 보관할 수 있습니다.
3. **수신인별 '마지막 편지' 보관함**
   - 배우자, 자녀, 친구 등 수신인 정보와 함께 개별 편지를 작성·녹음하여 저장합니다.
4. **회고록 미리보기 & 내보내기**
   - 완성된 회고록을 깔끔한 웹 카드북 형태로 미리 보고, **PDF 인쇄/저장** 또는 **공유 링크**로 생성할 수 있습니다.

---

## 화면 흐름 (User Flow)

```text
[시작 화면: 오늘의 질문]
        │
        ▼
[음성 / 텍스트로 이야기하기]
        │
        ▼
[AI가 다듬은 추억 카드 확인 & 사진 추가]
        │
        ▼
[수신인 지정 편지함 저장]
        │
        ▼
[나의 회고록 PDF / 링크 내보내기]

```

---

## 기술 스택

| 영역 | 기술 |
| --- | --- |
| **Frontend** | HTML / CSS / JavaScript (또는 React), Web Speech API (STT) |
| **Backend** | Python, FastAPI, Pydantic |
| **AI** | Google Gemini API (인터뷰 질문 생성 및 에세이 윤문) |
| **Database & Storage** | Supabase (PostgreSQL + 이미지/오디오 스토리지) |
| **Deployment** | Render (Backend), Vercel 또는 GitHub Pages (Frontend) |

---

## 프로젝트 구조 (예시)

```text
last-letter-mvp/
├── backend/
│   ├── main.py              # FastAPI 엔트리포인트 및 API 라우터
│   ├── models.py            # Pydantic 데이터 모델
│   ├── services/
│   │   └── gemini.py        # Gemini API 연동 (질문 생성 / 에세이 윤문)
│   ├── requirements.txt     # Python 의존성 목록
│   └── .env.example         # 환경 변수 템플릿
├── frontend/
│   ├── index.html           # 메인 UI (오늘의 질문, 회고록, 편지함)
│   ├── style.css            # 고가독성·접근성 중심 스타일
│   └── app.js               # 음성 인식 및 백엔드 API 통신
└── README.md

```

---

## 데이터베이스 스키마 (Supabase / PostgreSQL)

```sql
-- 사용자 테이블
CREATE TABLE users (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT NOT NULL,
  birth_year INT,
  created_at TIMESTAMPTZ DEFAULT now()
);

-- 추억 이야기 (회고록) 테이블
CREATE TABLE stories (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID REFERENCES users(id) ON DELETE CASCADE,
  question TEXT NOT NULL,
  raw_transcript TEXT NOT NULL,
  ai_essay TEXT,
  image_url TEXT,
  created_at TIMESTAMPTZ DEFAULT now()
);

-- 수신인별 마지막 편지 테이블
CREATE TABLE letters (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID REFERENCES users(id) ON DELETE CASCADE,
  recipient_name TEXT NOT NULL,
  recipient_contact TEXT,
  content TEXT,
  audio_url TEXT,
  updated_at TIMESTAMPTZ DEFAULT now()
);

```

---

## 환경 변수 설정 (`.env`)

`backend/.env` 파일을 생성하고 아래 값을 입력합니다.

```env
GEMINI_API_KEY=your_gemini_api_key
SUPABASE_URL=your_supabase_project_url
SUPABASE_KEY=your_supabase_anon_or_service_key

```

---

## 로컬 실행 방법

### 1. 저장소 클론 및 백엔드 실행

```bash
git clone [https://github.com/](https://github.com/)<your-username>/last-letter-mvp.git
cd last-letter-mvp/backend

# 가상환경 생성 및 활성화
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 패키지 설치
pip install -r requirements.txt

# 서버 실행
uvicorn main:app --reload --port 8000

```

### 2. 프론트엔드 실행

`frontend/index.html` 파일을 웹 브라우저로 열거나, Live Server 확장 프로그램(또는 `python -m http.server 3000`)으로 실행합니다.

---

## 주요 API 엔드포인트 (예정)

* `GET /api/question` : 오늘의 AI 인터뷰 질문 생성
* `POST /api/stories` : 사용자 원본 답변 저장 및 AI 에세이 윤문 생성
* `GET /api/stories/{user_id}` : 사용자의 회고록 카드 목록 조회
* `POST /api/letters` : 수신인별 마지막 편지 저장/수정
* `GET /api/letters/{user_id}` : 저장된 마지막 편지 목록 조회

---

## 향후 확장 계획

* [ ] 동의 기반 보이스 클로닝(TTS)을 활용한 음성 편지 낭독 기능
* [ ] 가족·지인 전용 보안 열람 링크 및 예약 발송 기능
* [ ] 회고록 챕터별 자동 목차 생성 및 인쇄용 레이아웃(PDF) 고도화

---

## 라이선스

MIT License

```

파일로 바로 다운로드할 수 있도록 생성해 드릴까요, 아니면 GitHub 업로드용으로 `backend/main.py` 초안 코드도 함께 작성해 드릴까요?

```