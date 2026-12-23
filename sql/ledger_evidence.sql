-- 기존 DB는 검토 후 SQL Editor에서 별도로 적용합니다. 실제 파일은 변경하지 않습니다.
create unique index if not exists transactions_id_member_unique on public.transactions(id, user_id);

create table if not exists public.ledger_attachments (
    id uuid primary key,
    transaction_id bigint not null,
    user_id uuid not null references public.users(id) on delete cascade,
    original_name text not null check (length(original_name) between 1 and 180),
    content_type text not null check (content_type in ('image/jpeg', 'image/png', 'image/webp', 'application/pdf')),
    size_bytes integer not null check (size_bytes between 1 and 10485760),
    storage_path text not null unique,
    content_hash text not null,
    status text not null default 'pending' check (status in ('pending', 'ready', 'deleting')),
    created_at timestamptz not null default now(),
    foreign key (transaction_id, user_id) references public.transactions(id, user_id) on delete cascade
);
create index if not exists ledger_attachments_transaction on public.ledger_attachments(transaction_id, user_id);

-- 업로드 예약을 직렬화해 동시에 첨부해도 거래당 10개를 넘지 않습니다.
create or replace function public.check_ledger_attachment_limit()
returns trigger language plpgsql set search_path = public as $$
begin
    perform pg_advisory_xact_lock(new.transaction_id);
    if (select count(*) from public.ledger_attachments where transaction_id = new.transaction_id) >= 10 then
        raise exception 'Ledger attachment limit exceeded';
    end if;
    return new;
end;
$$;
drop trigger if exists ledger_attachment_limit on public.ledger_attachments;
create trigger ledger_attachment_limit before insert on public.ledger_attachments
for each row execute function public.check_ledger_attachment_limit();
revoke all on function public.check_ledger_attachment_limit() from public, anon, authenticated;

alter table public.ledger_attachments enable row level security;
revoke all on public.ledger_attachments from anon, authenticated;
grant select, insert, update, delete on public.ledger_attachments to service_role;

-- 다른 정적 자산과 분리된 비공개 원본 저장소입니다.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('ledger-evidence', 'ledger-evidence', false, 10485760,
        array['image/jpeg', 'image/png', 'image/webp', 'application/pdf'])
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

-- 다른 permissive 정책이 있더라도 이 버킷은 서버 전용으로 유지합니다.
drop policy if exists ledger_evidence_server_only on storage.objects;
create policy ledger_evidence_server_only on storage.objects as restrictive
for all to anon, authenticated
using (bucket_id <> 'ledger-evidence') with check (bucket_id <> 'ledger-evidence');

-- AI 자동 등록 재시도 시 같은 증빙으로 거래가 중복 생성되지 않도록 합니다.
alter table public.transactions add column if not exists client_request_id uuid;
alter table public.transactions add column if not exists request_hash text;
create unique index if not exists transactions_member_request_unique
on public.transactions(user_id, client_request_id) where client_request_id is not null;
