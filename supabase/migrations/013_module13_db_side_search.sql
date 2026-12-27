-- ============================================================================
-- 模組 13：資料庫端混合檢索（解決文件變多後變慢、超過 1000 筆漏資料的問題）
--
-- 原本的做法：每問一個問題，後端把「所有可見分塊連同向量」整批抓回 Python 逐筆計算相似度。
--   1. 文件一多就很慢（每個分塊的向量有 768 個數字）
--   2. PostgREST 單次最多回傳 1000 筆，超過的分塊會被悄悄丟掉 → 查不到明明存在的資料
--
-- 新的做法：由資料庫用 HNSW 向量索引直接找出最相近的分塊，只回傳前幾名。
-- 可見性規則（地區公開／本社／管理員）也在同一個查詢裡套用，與 can_view_document() 一致。
--
-- 這兩個函數的「所屬社」是由呼叫端傳入的，因此只開放給後端的 service_role 呼叫；
-- 另外函數以呼叫者身分執行（security invoker），即使被其他角色呼叫也仍受 RLS 限制。
-- 本檔可重複執行（idempotent）
-- ============================================================================

-- 把關鍵字裡的 LIKE 萬用字元（% _ \）變成一般文字，避免使用者輸入影響比對
create or replace function public.escape_like(txt text)
returns text
language sql immutable
as $$
    select replace(replace(replace(txt, E'\\', E'\\\\'), '%', E'\\%'), '_', E'\\_')
$$;

-- 此使用者在這次查詢中可檢索的文件（含類別過濾：若沒有任何文件屬於該類別，則不過濾）
create or replace function public.searchable_documents(
    p_club_id uuid,
    p_is_admin boolean,
    p_document_id uuid default null,
    p_category text default null
)
returns table (
    id uuid,
    filename text,
    scope text,
    category text,
    event_or_year text,
    updated_at timestamptz
)
language sql stable
as $$
    with visible as (
        select
            d.id,
            d.filename,
            d.scope,
            c0.metadata -> 'extracted_metadata' ->> 'category' as category,
            c0.metadata -> 'extracted_metadata' ->> 'event_or_year' as event_or_year,
            d.updated_at
        from public.documents d
        left join lateral (
            select dc.metadata
            from public.document_chunks dc
            where dc.document_id = d.id and dc.chunk_index = 0
            limit 1
        ) c0 on true
        where d.status = 'completed'
          and (
              coalesce(p_is_admin, false)
              or d.scope = 'district'
              or (p_club_id is not null and d.club_id = p_club_id)
          )
          and (p_document_id is null or d.id = p_document_id)
    )
    select v.id, v.filename, v.scope, v.category, v.event_or_year, v.updated_at
    from visible v
    where p_category is null
       or v.category = p_category
       or not exists (select 1 from visible v2 where v2.category = p_category)
$$;

-- 軌道 B：向量語意檢索（使用 HNSW 索引，只回傳最相近的前 match_count 筆）
create or replace function public.search_chunks_by_vector(
    query_embedding vector(768),
    p_club_id uuid,
    p_is_admin boolean,
    p_document_id uuid default null,
    p_category text default null,
    match_threshold float default 0.2,
    match_count int default 24
)
returns table (
    id uuid,
    document_id uuid,
    filename text,
    scope text,
    category text,
    event_or_year text,
    chunk_index int,
    content text,
    similarity float
)
language plpgsql
as $$
begin
    -- 多數分塊屬於其他社時，索引先找到的候選可能被權限濾掉而不足額；
    -- 加大候選數，並在支援的 pgvector 版本（0.8 以上）啟用「不足就繼續找」。
    perform set_config('hnsw.ef_search', '200', true);
    begin
        perform set_config('hnsw.iterative_scan', 'relaxed_order', true);
    exception when others then
        null;  -- 舊版 pgvector 沒有這個參數，略過即可
    end;

    return query
    select
        dc.id,
        dc.document_id,
        s.filename,
        s.scope,
        s.category,
        s.event_or_year,
        dc.chunk_index,
        dc.content,
        (1 - (dc.embedding <=> query_embedding))::float as similarity
    from public.document_chunks dc
    join public.searchable_documents(p_club_id, p_is_admin, p_document_id, p_category) s
        on s.id = dc.document_id
    where (1 - (dc.embedding <=> query_embedding)) >= match_threshold
    order by dc.embedding <=> query_embedding asc
    limit greatest(1, least(match_count, 100));
end;
$$;

-- 軌道 A：關鍵字檢索（命中越多個關鍵字排越前，其次較新的文件）
create or replace function public.search_chunks_by_keywords(
    keywords text[],
    p_club_id uuid,
    p_is_admin boolean,
    p_document_id uuid default null,
    p_category text default null,
    match_count int default 40
)
returns table (
    id uuid,
    document_id uuid,
    filename text,
    scope text,
    category text,
    event_or_year text,
    chunk_index int,
    content text,
    keyword_matches int
)
language sql stable
as $$
    with kws as (
        select distinct '%' || public.escape_like(k) || '%' as pattern
        from unnest(keywords) as k
        where length(btrim(k)) >= 2
    )
    select
        dc.id,
        dc.document_id,
        s.filename,
        s.scope,
        s.category,
        s.event_or_year,
        dc.chunk_index,
        dc.content,
        (select count(*) from kws where dc.content ilike kws.pattern)::int as keyword_matches
    from public.document_chunks dc
    join public.searchable_documents(p_club_id, p_is_admin, p_document_id, p_category) s
        on s.id = dc.document_id
    where exists (select 1 from kws where dc.content ilike kws.pattern)
    order by keyword_matches desc, s.updated_at desc, dc.document_id, dc.chunk_index asc
    limit greatest(1, least(match_count, 200));
$$;

-- 只允許後端（service_role）呼叫
revoke all on function public.searchable_documents(uuid, boolean, uuid, text) from public, anon, authenticated;
revoke all on function public.search_chunks_by_vector(vector, uuid, boolean, uuid, text, float, int) from public, anon, authenticated;
revoke all on function public.search_chunks_by_keywords(text[], uuid, boolean, uuid, text, int) from public, anon, authenticated;
grant execute on function public.searchable_documents(uuid, boolean, uuid, text) to service_role;
grant execute on function public.search_chunks_by_vector(vector, uuid, boolean, uuid, text, float, int) to service_role;
grant execute on function public.search_chunks_by_keywords(text[], uuid, boolean, uuid, text, int) to service_role;
