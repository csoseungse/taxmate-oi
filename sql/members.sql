-- 기존 데이터 보존: 기존 회원의 username/password_hash는 NULL로 유지됩니다.
-- Supabase SQL Editor에서 검토 후 별도로 적용하세요.
alter table public.users add column if not exists username text unique;
alter table public.users add column if not exists password_hash text;
alter table public.users add column if not exists is_admin boolean not null default false;
create table if not exists public.member_sessions (
    token_hash text primary key,
    user_id uuid not null references public.users(id) on delete cascade,
    expires_at timestamptz not null
);
create index if not exists member_sessions_user_id_idx on public.member_sessions(user_id);
alter table public.member_sessions enable row level security;
alter table public.users enable row level security;
revoke all on public.member_sessions from anon, authenticated;
revoke all on public.users from anon, authenticated;
-- 신규 가입한 관리 대상 계정에만 SQL Editor에서 관리자 권한을 부여하세요.
-- update public.users set is_admin = true where username = '선택한_아이디';

-- 서버의 service_role만 회원별 데이터에 접근합니다.
alter table public.transactions enable row level security;
alter table public.chat_logs enable row level security;
revoke all on public.transactions from anon, authenticated;
revoke all on public.chat_logs from anon, authenticated;
