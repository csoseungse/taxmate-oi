**권리 통역기(RightTranslator)** MVP를 GitHub에 바로 올릴 수 있도록 작성한 `README.md`입니다. 아래 내용을 복사해 프로젝트 루트 폴더에 `README.md`로 저장하세요.

```markdown
# 권리 통역기 (RightTranslator) — 계약서·행정문서 '숨은 독소조항' 방패

> **"어려운 계약서 사진 한 장, 내 편에서 쉽게 통역해 드립니다."**

고령층, 외국인 근로자, 사회초년생, 영세 소상공인이 스마트폰 웹 브라우저에서 계약서·행정문서 사진 한 장만 올리면 **개인정보를 가린 뒤 불리한 조항을 탐지하고, 쉬운 말과 다국어(EN/VI/ZH)로 통역**해 주는 사회공헌 AI 웹 서비스(MVP)입니다.

---

## 주요 기능 (MVP)

1. **문서 촬영·업로드 & 개인정보 자동 마스킹**
   - 전세·월세 계약서, 근로계약서, 가맹·용역 계약서 이미지(JPG/PNG) 및 PDF 업로드 지원
   - 분석 과정에서 주민등록번호, 계좌번호, 연락처 등 민감정보를 `[가림]` 처리하고 **원본 이미지는 서버에 보관하지 않는 무보관 원칙** 지향
2. **숨은 독소조항 탐지 & 위험도 신호등**
   - 조항별 위험도를 **🔴 위험(독소조항)**, **🟡 주의(확인 필요)**, **🟢 안심(표준 조항)** 3단계로 분류
3. **'쉬운 말' & 다국어 직관 통역**
   - 법률 용어·한자어를 일상 언어로 풀고, 선택한 언어(`ko`, `en`, `vi`, `zh`)로 통역 제공
   - 각 위험 조항에 대해 상대방에게 수정을 요청할 수 있는 **복사형 협상 멘트** 제공
4. **리포트 내보내기 & 상담 연계**
   - 요약 리포트(PDF/공유) 저장 및 법률구조공단·노무 상담 등 후속 연결 안내

---

## 화면 흐름 (User Flow)

```text
[메인 화면]
  ├─ 문서 종류 선택 (전세·월세 / 근로 / 일반·용역)
  ├─ 언어 선택 (한국어 쉬운말 / EN / VI / ZH)
  └─ [사진 찍기 / 파일 올리기]
        │
        ▼
[분석 중 화면] (개인정보 마스킹 안내 · 진행 상태 표시)
        │
        ▼
[결과 리포트 화면]
  ├─ 전체 위험도 신호등 요약
  ├─ 원문 조항 vs 쉬운 말 통역 카드 (수정 요청 멘트 복사)
  └─ [PDF 저장] / [무료 상담 안내]

```

---

## 기술 스택

| 영역 | 기술 |
| --- | --- |
| **Frontend** | HTML / CSS / JavaScript (또는 React), 모바일 카메라 즉시 호출(`capture="environment"`) |
| **Backend** | Python, FastAPI, Pydantic |
| **AI & Vision** | Google Gemini API (멀티모달 문서 분석 및 JSON 구조화 출력) |
| **Database (선택)** | Supabase PostgreSQL (원본 이미지 제외, 마스킹된 분석 요약만 저장) |
| **Deployment** | Render (Backend), Vercel 또는 GitHub Pages (Frontend) |

---

## 프로젝트 구조 (예시)

```text
right-translator-mvp/
├── backend/
│   ├── main.py              # FastAPI 엔트리포인트 및 분석 라우터
│   ├── models.py            # Pydantic 요청/응답 스키마
│   ├── services/
│   │   └── analyzer.py      # Gemini 멀티모달 호출 및 JSON 파싱
│   ├── requirements.txt     # Python 의존성 목록
│   └── .env.example         # 환경 변수 템플릿
├── frontend/
│   ├── index.html           # 업로드, 신호등 요약, 조항 카드 UI
│   ├── style.css            # 고대비 큰 글씨 접근성 스타일
│   └── app.js               # API 연동 및 결과 렌더링
└── README.md

```

---

## 데이터베이스 스키마 (Supabase / PostgreSQL, 선택)

```sql
CREATE TABLE analyses (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doc_type TEXT NOT NULL,         -- lease | labor | contract
  language TEXT NOT NULL,         -- ko | en | vi | zh
  overall_risk TEXT NOT NULL,     -- high | medium | low
  disclaimer TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE clauses (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  analysis_id UUID REFERENCES analyses(id) ON DELETE CASCADE,
  risk_level TEXT NOT NULL,       -- red | yellow | green
  original_text TEXT NOT NULL,
  plain_explanation TEXT NOT NULL,
  negotiation_tip TEXT,
  legal_basis TEXT
);

```

---

## 환경 변수 설정 (`.env`)

`backend/.env` 파일을 생성하고 아래 값을 설정합니다.

```env
GEMINI_API_KEY=your_gemini_api_key
SUPABASE_URL=your_supabase_project_url
SUPABASE_KEY=your_supabase_anon_or_service_key

```

---

## 로컬 실행 방법

### 1. 백엔드 실행

```bash
git clone [https://github.com/](https://github.com/)<your-username>/right-translator-mvp.git
cd right-translator-mvp/backend

python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

pip install -r requirements.txt
uvicorn main:app --reload --port 8000

```

### 2. 프론트엔드 실행

`frontend/index.html`을 열거나 로컬 정적 서버로 실행합니다.

```bash
cd ../frontend
python -m http.server 3000

```

---

## 주요 API 엔드포인트 (예정)

* `POST /api/analyze` : 문서 이미지/PDF 업로드 후 독소조항 분석 및 JSON 반환
* `GET /api/analyses/{analysis_id}` : 저장된 분석 요약 및 조항 카드 조회

---

## 면책 고지 (Disclaimer)

본 서비스의 AI 분석 결과는 참고용 정보 제공을 목적으로 하며, **공인된 법률 자문이나 법적 효력을 대체하지 않습니다.** 분쟁이 발생했거나 서명 직전이라면 대한법률구조공단, 고용노동부 상담센터, 변호사·노무사 등 전문가와 반드시 재확인하세요.

---

## 향후 확장 계획

* [ ] 주택임대차보호법·근로기준법 조문 기반 RAG 파이프라인 적용
* [ ] 음성 낭독(TTS)으로 시각·고령 사용자 청취 지원
* [ ] PDF 리포트 자동 생성 및 상담 기관 연결 링크 고도화

---

## 라이선스

MIT License

```

<ElicitationsGroup message="이어서 진행할 작업입니다:">
  <Elicitation label="FastAPI 백엔드 main.py 초안 작성" query="권리 통역기 MVP용 FastAPI 백엔드 main.py와 Pydantic 모델 초안 코드를 작성해 줘."/>
  <Elicitation label="브라우저용 HTML/JS 프로토타입 제작" query="권리 통역기 MVP를 브라우저에서 바로 눌러볼 수 있는 HTML/CSS/JS 프로토타입을 만들어 줘."/>
</ElicitationsGroup>

```