render 차례

깃허브 파일에서 
위에 세팅에 가서
왼쪽 application 가서
file 찾고
select

render 에가서
new - webservice
저장소선택
Build Command: pip install -r requirements.txt
Start Command: uvicorn app.main:app --host 0.0.0.0 --port $PORT

Render의 Environment에 다음 변수를 등록합니다.
SUPABASE_URL
SUPABASE_SERVICE_ROLE_KEY
OPENAI_API_KEY
선택 사항: OPENAI_MODEL (gpt-4o-mini 기본값),

배포 후 https://<서비스주소>.onrender.com/health, /docs, /에 접속해 확인합니다.