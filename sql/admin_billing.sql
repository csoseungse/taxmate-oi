-- 기존 설치: vat_filings.sql 적용 후 이 파일을 검토하여 별도로 적용합니다.
alter table public.vat_filings
    add column if not exists document_revision integer not null default 1,
    add column if not exists final_tax_amount bigint,
    add column if not exists confirmed_at timestamptz,
    add column if not exists confirmed_by uuid references public.users(id),
    add column if not exists confirmation_note text;

create table if not exists public.service_fee_settings (
    id text primary key check (id = 'vat_document_download'),
    fee_amount integer check (fee_amount between 1 and 10000000),
    currency text not null default 'KRW' check (currency = 'KRW'),
    version integer not null default 1 check (version >= 1),
    updated_by uuid references public.users(id),
    updated_at timestamptz not null default now()
);
insert into public.service_fee_settings(id) values ('vat_document_download') on conflict(id) do nothing;

create table if not exists public.document_payment_orders (
    id uuid primary key,
    order_number text not null unique,
    user_id uuid not null references public.users(id) on delete cascade,
    filing_id uuid not null references public.vat_filings(id) on delete cascade,
    document_revision integer not null check (document_revision >= 1),
    amount integer not null check (amount between 1 and 10000000),
    currency text not null default 'KRW' check (currency = 'KRW'),
    fee_settings_version integer not null,
    status text not null default 'pending' check (status in ('pending','paid','cancelled','refunded')),
    provider text,
    provider_payment_id text unique,
    payment_verified_at timestamptz,
    created_at timestamptz not null default now(),
    unique(filing_id, document_revision),
    check (status <> 'paid' or (provider is not null and provider_payment_id is not null and payment_verified_at is not null))
);
create index if not exists document_payment_orders_member on public.document_payment_orders(user_id, created_at desc);
alter table public.service_fee_settings enable row level security;
alter table public.document_payment_orders enable row level security;
revoke all on public.service_fee_settings from anon, authenticated;
revoke all on public.document_payment_orders from anon, authenticated;
grant select, update on public.service_fee_settings to service_role;
grant select, insert, update on public.document_payment_orders to service_role;

-- 파일 응답 이력이며 클라이언트의 실제 저장 완료를 보장하지 않습니다.
create table if not exists public.document_download_events (
    id uuid primary key default gen_random_uuid(),
    filing_id uuid not null references public.vat_filings(id) on delete cascade,
    user_id uuid not null references public.users(id) on delete cascade,
    document_revision integer not null check (document_revision >= 1),
    format text not null check (format in ('csv', 'json', 'html')),
    created_at timestamptz not null default now()
);
create index if not exists document_download_events_filing on public.document_download_events(filing_id, created_at desc);
alter table public.document_download_events enable row level security;
revoke all on public.document_download_events from anon, authenticated;
grant select, insert on public.document_download_events to service_role;
