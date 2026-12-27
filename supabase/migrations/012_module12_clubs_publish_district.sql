-- ============================================================================
-- 模組 12：開放各社帳號上傳「地區公開」文件（供執秘發布分區／地區訊息）
-- 分區訊息不另設權限層級，一律以 scope='district' 發布，全地區社友皆可查閱。
-- 後端上傳走 Service Role 連線，本檔是讓資料庫層的 RLS 規則與後端一致。
-- 本檔可重複執行（idempotent）
-- ============================================================================
drop policy if exists "Members insert documents in own scope" on public.documents;
create policy "Members insert documents in own scope" on public.documents
    for insert with check (
        auth.uid() = user_id
        and (
            (scope = 'club' and club_id = public.current_club_id())
            or (scope = 'district' and (public.is_admin() or public.current_club_id() is not null))
        )
    );
