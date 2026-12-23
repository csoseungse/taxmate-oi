# 공식 세법·공개 사례 RAG 운영

## 이번 변경의 범위

기존의 출처 없는 예시 5건을 자동 적재하던 동작을 제거했습니다. 법령과 공개 사례를 따로 검색하고, 의미 유사도와 한국어 키워드 순위를 결합합니다. 기본 검색량은 법령 8개 청크와 사례 3개 청크이며 같은 문서는 우선 2개 청크까지 사용해 다른 법령·사례를 확보하고, 남는 검색량은 관련 청크로 채웁니다. 검색된 문서가 적으면 이보다 적게 사용합니다. 대화 이력은 현재 브라우저 대화의 최근 6개 메시지만 전송합니다. 개인 상담 로그를 공용 사례 검색 대상으로 사용하지 않습니다.

답변은 요약, 법령·조건, 공개 사례의 사실관계와 차이점, 증빙·다음 행동, 추가 질문을 안내합니다. [S1] 형태의 출처 번호와 공식 원문을 표시합니다. 번호 유효성을 검사하지만 개별 문장이 실제 자료로 뒷받침되는지까지 자동 보증하는 것은 아닙니다. 유사도는 정답 확률이 아닙니다. 근거가 없으면 추측 대신 자료 부족을 안내합니다.

## 1. 법령 API 발급

- [국가법령정보 공동활용](https://open.law.go.kr/)에 가입하고 OPEN API 이용을 신청합니다.
- [시행일 법령 목록](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdListGuide)과 [시행일 법령 본문](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=lsEfYdInfoGuide) 서비스 사용 권한과 실행 서버 공인 IP 등록 여부를 확인합니다.
- 해석례 색인도 수집하려면 [국세청 법령해석 목록 API](https://open.law.go.kr/LSO/openApi/guideResult.do?htmlName=cgmExpcNtsListGuide) 이용 권한을 확인합니다. 서비스 승인 정책은 제공기관 안내를 따릅니다.
- 승인된 OC 값을 저장소 루트 `.env`의 `LAW_API_OC`에 설정합니다. 채팅이나 프론트엔드에는 넣지 않습니다.

## 2. 수집 대상과 무료 원문 수집

`data/tax_sources.json`은 국세·지방세·국제조세·징수·조세범 등 법률 27종을 정의합니다. 각각 이름이 일치하는 현행 법률·시행령·시행규칙 전문을 목록에서 찾아 수집합니다. 특정 주제의 행정규칙·고시·조약까지 전부 망라하는 목록은 아닙니다. 필요한 법률은 manifest에 추가하거나 `--law`로 지정합니다.

```powershell
# 키·네트워크 없이 수집 범위 확인
.venv/Scripts/python.exe scripts/collect_tax_sources.py --plan

# 처음에는 한 법률과 하위법령으로 확인
.venv/Scripts/python.exe scripts/collect_tax_sources.py --law 부가가치세법

# manifest의 전체 법률과 각 하위법령 수집
.venv/Scripts/python.exe scripts/collect_tax_sources.py
```

수집은 무료 공식 원문 조회이며 임베딩 생성·DB 쓰기를 하지 않습니다. `data/collected_laws.jsonl`과 누락·별도 검토 사항을 담은 `data/collected_laws.report.json`을 생성합니다. 오류 시 기존 결과 파일을 덮어쓰지 않습니다. OC 인증값은 결과나 오류 메시지에 남기지 않습니다.

본문의 조·항·호·목, 부칙, 텍스트로 제공되는 별표를 보관합니다. PDF/HWP/이미지 첨부만 있는 별표는 본문을 확보한 것으로 간주하지 않으며 보고서에 남깁니다. 해당 별표를 추출·검토하기 전에는 전문 수록 완료로 표시하지 마세요. 시행 예정 조문은 제외하고 보고서에 기록하므로 현재 효력의 이전 조문을 추가 확인해야 합니다. 하위법령이 반환되지 않으면 존재 여부·별도 명칭을 확인하세요.

## 3. 공개 상담·질의회신·판례 확보

[국세청 공식 안내](https://www.nts.go.kr/nts/cm/cntnts/cntntsView.do?cntntsId=109144)의 공개 상담사례, [국세법령정보시스템](https://taxlaw.nts.go.kr/)의 공개 질의회신·사전답변, 대법원·조세심판원의 공개 자료를 대상으로 합니다. 로그인한 개인의 비공개 상담 내역은 수집하지 않습니다.

```powershell
# 관련 해석례의 모든 목록 페이지와 공식 상세 링크를 로컬에 수집
.venv/Scripts/python.exe scripts/collect_tax_sources.py --case-query 식대 --case-query 매입세액 --output data/case_index.jsonl
```

국세청 해석례 API는 **목록 API**입니다. 색인 파일은 상담 근거로 적재할 수 없습니다. 원문 페이지의 공개 본문을 확보하고 사실관계·질의·회신·회신일·관련 법령을 검토한 뒤 아래 JSONL 형식으로 작성합니다. 사이트 접근 제한이나 동적 화면을 목록·요약만으로 전문 확보했다고 처리하지 않습니다.

`data/public_cases.jsonl`에는 공식 원문에서 확인한 **실제 회신 요약 3건**을 포함했습니다. 전문이나 전체 상담사례 모음이 아닙니다. 본인 식대(2017년), 위탁판매 전표(2013년), 여러 간이과세 사업장의 납부면제 판단(2026년)에 관한 자료이며 회신 당시의 법령과 사실관계를 전제로 합니다. 과거 사례가 현재도 그대로 유효하다는 뜻은 아닙니다.

추가 자료는 `data/reviewed_cases.jsonl`처럼 로컬 파일에 한 줄당 한 문서로 저장합니다. 예시 형식은 `data/public_cases.jsonl`을 참고하세요.

| 필드 | 설명 |
| --- | --- |
| `document_key` | 안정적인 원문 ID. 같은 문서 갱신 시 동일 값 유지 |
| `source_type` | `law`, `decree`, `rule`, `consultation`, `interpretation`, `precedent`, `guide` |
| `category`, `title`, `content` | 세목, 제목, 실제 원문 또는 검토된 요약. 사례는 사실관계·질문·회신·제한사항 포함 |
| `source_name`, `source_url` | 공식 기관과 HTTPS 원문 링크 |
| `law_ref` | 법령명·조문 또는 회신번호 |
| `effective_from`, `effective_to` | 법령 시행일·적용 종료일. 종료일을 모르면 생략하되 과거 적용의 완전성을 주장하지 않음 |
| `published_on` | 사례의 실제 회신일/게시일. 수집일로 대체하지 않음 |
| `retrieved_on` | 원문 확인일 |
| `verified` | 원문·출처·날짜·공개 범위 검토 후 `true`. 현재 법령에 대한 유효성을 보증하는 표시가 아님 |

기관이 공개했어도 불필요한 개인정보·사업자 식별정보를 제거하고 재사용 조건을 확인합니다. 실제 사용자 상담 로그는 자동 학습하거나 공용 자료로 공유하지 않습니다.

## 4. DB 변경과 검토 후 적재

기존 설치는 `sql/rag_knowledge.sql`을 먼저 검토한 뒤 Supabase SQL Editor에서 적용합니다. 신규 설치는 확장된 `sql/schema.sql`을 적용합니다. 앱과 수집 도구는 운영 스키마를 자동 변경하지 않습니다. 기존 데이터는 보존하되 출처 검증 없는 과거 샘플은 새 검색에서 제외됩니다. RLS 및 함수 실행 권한으로 DB 접근은 서버 `service_role`로 제한합니다.

```powershell
# 형식·날짜·청크 수 검증만: DB·OpenAI 호출 없음
.venv/Scripts/python.exe scripts/ingest_tax_law.py --input data/collected_laws.jsonl
.venv/Scripts/python.exe scripts/ingest_tax_law.py --input data/public_cases.jsonl

# 원문 및 비용 검토 후에만 실행: 유료 임베딩 생성 + 실제 DB 쓰기
.venv/Scripts/python.exe scripts/ingest_tax_law.py --input data/collected_laws.jsonl --apply
.venv/Scripts/python.exe scripts/ingest_tax_law.py --input data/public_cases.jsonl --apply
```

1600자 이내 청크에 최대 180자 중첩을 두며 검색·적재·SQL의 임베딩 차원은 모두 768입니다. 문서 내용·출처·적용 날짜의 해시와 모델 ID가 같으면 재임베딩을 건너뜁니다. 한 문서의 모든 청크 임베딩이 성공한 뒤 DB 트랜잭션으로 새 버전을 활성화합니다. 이전 버전은 삭제하지 않고 비활성화합니다. 여러 문서를 적재하다 실패하면 이미 완료한 문서는 유지되며 실패 문서는 이전 버전이 유지됩니다. 재실행할 수 있습니다. 일반적인 청킹은 조문 중간에서 나뉠 수 있으므로 인접 문맥·원문도 함께 확인해야 합니다.

## 5. 적용 확인·갱신

로그인 후 상담 화면의 **적재 자료 현황 확인**을 누르면 실제 활성·검증 자료의 문서 수·청크 수·최종 확인일을 조회합니다 (`GET /tax/knowledge/status`). `/health`는 데이터 수록·검색·AI 품질을 확인하는 검사가 아닙니다.

법령 갱신 시 같은 수집·검토·미리보기·적재 순서를 반복합니다. 공식 API 원문 변경과 별표 누락을 검토하세요. 수집 대상에서 사라진 법령은 자동 폐지 처리하지 않으므로 운영자가 적용 종료일 또는 활성 여부를 별도 검토해야 합니다. 자동 예약 실행은 포함하지 않았습니다.

`POST /tax/ask`의 기존 필드를 유지하며 `case_k`(기본 3, 0이면 사례 제외), `as_of`(생략 시 오늘), `history`(user/assistant 최근 6개)를 추가했습니다. `top_k`는 기본 8입니다. 응답은 기존 `answer`, `references`에 `as_of`, `retrieval`, `warnings`를 추가합니다. API가 질문에 적힌 귀속연도를 추측해서 기준일을 바꾸지 않으므로 과거 거래는 기준일도 지정하세요. 현재 수집기는 현행법을 수집하며 **과거 법령 연혁을 자동 확보하지 않습니다**. 이전 버전도 비활성화되므로 과거 기준 상담에는 검토한 역사적 자료를 별도 문서로 적재해야 합니다.

## 검증

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests -v
.venv/Scripts/python.exe -m compileall -q app scripts tests
node --check frontend/assets/rag.js
```

로컬 자동 테스트는 공식 API·DB·유료 AI를 모의 객체로 대체합니다. 운영 SQL 적용, 실제 수집 결과, 실질적 인용 정확성과 전문가 평가를 대신하지 않습니다.
