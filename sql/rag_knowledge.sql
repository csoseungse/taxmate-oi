-- 기존 DB: 이 파일을 검토 후 SQL Editor에서 적용합니다. 기존 행은 삭제하지 않습니다.
-- 출처/시행일을 확인하지 않은 과거 샘플은 v2 검색에 포함하지 않습니다.
alter table public.tax_knowledge_vectors
    add column if not exists document_key text,
    add column if not exists source_type text,
    add column if not exists source_name text,
    add column if not exists source_url text,
    add column if not exists effective_from date,
    add column if not exists effective_to date,
    add column if not exists published_on date,
    add column if not exists retrieved_on date,
    add column if not exists verified boolean not null default false,
    add column if not exists is_active boolean not null default true,
    add column if not exists chunk_index integer,
    add column if not exists content_hash text,
    add column if not exists embedding_model text;

create unique index if not exists tax_knowledge_document_chunk_version
on public.tax_knowledge_vectors(document_key, content_hash, chunk_index);
create index if not exists tax_knowledge_verified_type
on public.tax_knowledge_vectors(source_type) where verified and is_active;

alter table public.tax_knowledge_vectors enable row level security;
revoke all on public.tax_knowledge_vectors from anon, authenticated;

-- 1문서의 모든 청크 임베딩 성공 후 한 트랜잭션에서 버전을 교체합니다.
create or replace function public.replace_tax_document(p_rows jsonb)
returns integer language plpgsql set search_path = public as $$
declare
    doc_key text;
    version_hash text;
    result_count integer;
begin
    if jsonb_typeof(p_rows) <> 'array' or jsonb_array_length(p_rows) = 0 then
        raise exception 'Nonempty document chunks required';
    end if;
    doc_key := p_rows->0->>'document_key';
    version_hash := p_rows->0->>'content_hash';
    if doc_key is null or version_hash is null or exists (
        select 1 from jsonb_array_elements(p_rows) r
        where r->>'document_key' is distinct from doc_key
           or r->>'content_hash' is distinct from version_hash
           or (r->>'verified')::boolean is distinct from true
           or jsonb_array_length(r->'embedding') <> 768
    ) then raise exception 'Invalid document version or embedding'; end if;
    perform pg_advisory_xact_lock(hashtextextended(doc_key, 0));
    insert into public.tax_knowledge_vectors (
        document_key, category, source_type, source_name, source_url, law_ref, title, content,
        effective_from, effective_to, published_on, retrieved_on, verified, is_active,
        chunk_index, content_hash, embedding_model, embedding
    ) select doc_key, r->>'category', r->>'source_type', r->>'source_name', r->>'source_url',
        r->>'law_ref', r->>'title', r->>'content',
        (r->>'effective_from')::date, (r->>'effective_to')::date,
        (r->>'published_on')::date, (r->>'retrieved_on')::date, true, true,
        (r->>'chunk_index')::integer, version_hash, r->>'embedding_model',
        (r->>'embedding')::vector(768)
    from jsonb_array_elements(p_rows) r
    on conflict (document_key, content_hash, chunk_index) do update
    set is_active = true, embedding = excluded.embedding,
        embedding_model = excluded.embedding_model, retrieved_on = excluded.retrieved_on;
    get diagnostics result_count = row_count;
    update public.tax_knowledge_vectors set is_active = false
    where document_key = doc_key and content_hash <> version_hash;
    return result_count;
end;
$$;

-- 의미 검색 + 한국어 키워드 부분일치 검색의 순위를 RRF로 결합합니다.
-- cosine similarity와 검색 순위 점수는 서로 다른 값입니다.
create or replace function public.search_tax_knowledge_v2(
    query_embedding vector(768), keywords text[], source_types text[],
    as_of date, model_name text, match_count integer default 20
) returns setof jsonb language sql stable set search_path = public as $$
    with eligible as (
        select t.*, 1 - (t.embedding <=> query_embedding) as similarity,
            (select count(*) from unnest(keywords) k
             where length(k) >= 2 and strpos(lower(coalesce(t.law_ref,'') || ' ' || t.title || ' ' || t.content), lower(k)) > 0) as hits
        from public.tax_knowledge_vectors t
        where t.verified and t.is_active and t.source_type = any(source_types)
          and t.embedding_model = model_name and t.embedding is not null
          and t.source_url is not null
          and (t.effective_from is null or t.effective_from <= as_of)
          and (t.effective_to is null or t.effective_to >= as_of)
          and (t.published_on is null or t.published_on <= as_of)
    ), semantic as (
        select id, row_number() over (order by similarity desc, id) as rank
        from eligible where similarity >= 0.25 order by similarity desc, id limit 80
    ), lexical as (
        select id, row_number() over (order by hits desc, similarity desc, id) as rank
        from eligible where hits > 0 order by hits desc, similarity desc, id limit 80
    ), ranked as (
        select e.*, coalesce(1.0/(60+s.rank),0) + coalesce(1.0/(60+l.rank),0) as retrieval_score
        from eligible e left join semantic s using(id) left join lexical l using(id)
        where s.id is not null or l.id is not null
    ) select to_jsonb(r) - 'embedding' from ranked r
      order by retrieval_score desc, id limit greatest(1, least(match_count, 40));
$$;

revoke all on function public.replace_tax_document(jsonb) from public, anon, authenticated;
revoke all on function public.search_tax_knowledge_v2(vector, text[], text[], date, text, integer) from public, anon, authenticated;
grant execute on function public.replace_tax_document(jsonb) to service_role;
grant execute on function public.search_tax_knowledge_v2(vector, text[], text[], date, text, integer) to service_role;

create or replace function public.tax_knowledge_status()
returns table(source_type text, documents bigint, chunks bigint, last_retrieved date)
language sql stable set search_path = public as $$
    select source_type, count(distinct document_key), count(*), max(retrieved_on)
    from public.tax_knowledge_vectors where verified and is_active
    group by source_type order by source_type;
$$;
revoke all on function public.tax_knowledge_status() from public, anon, authenticated;
grant execute on function public.tax_knowledge_status() to service_role;
