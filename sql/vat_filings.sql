-- 검토 후 Supabase SQL Editor에 적용합니다. 실제 홈택스 제출은 수행하지 않습니다.
create table if not exists public.vat_filings (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references public.users(id) on delete cascade,
    period_start date not null,
    period_end date not null,
    status text not null default 'draft'
        check (status in ('draft', 'ready', 'receipt_recorded', 'cancelled')),
    version integer not null default 1 check (version >= 1),
    snapshot jsonb not null,
    checks jsonb not null default '{}'::jsonb,
    events jsonb not null default '[]'::jsonb,
    receipt_number text,
    receipt_date date,
    reported_tax_amount bigint,
    receipt_verification text check (receipt_verification = 'user_reported'),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (period_end >= period_start and period_end - period_start <= 365),
    check (status <> 'receipt_recorded' or
           (receipt_number is not null and receipt_date is not null and
            reported_tax_amount is not null and receipt_verification is not null and receipt_verification = 'user_reported'))
);

create unique index if not exists vat_filings_active_period
on public.vat_filings(user_id, period_start, period_end) where status <> 'cancelled';
create unique index if not exists vat_filings_reported_receipt
on public.vat_filings(user_id, receipt_number) where receipt_number is not null;
create index if not exists vat_filings_member_created on public.vat_filings(user_id, created_at desc);

alter table public.vat_filings enable row level security;
revoke all on public.vat_filings from anon, authenticated;
grant select, insert, update on public.vat_filings to service_role;
