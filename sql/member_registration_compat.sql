-- 검토 전용: 사용자 승인 후 Supabase SQL Editor에서 적용합니다.
-- users를 공유하는 다른 앱이 Supabase Auth 연동을 사용하는지 먼저 확인하세요.
-- 자체 아이디/비밀번호 가입을 허용하므로 Auth 회원 존재 보장이 해제됩니다.
-- 기존 회원 데이터와 Auth 계정은 삭제하지 않습니다.
begin;
alter table public.users alter column id set default gen_random_uuid();
alter table public.users drop constraint if exists users_auth_user_fkey;
commit;
