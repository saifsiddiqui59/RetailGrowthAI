-- Candidate: fix feature7_attach_review_draft for real F4 drafts.
-- The canonical F4 storyboard (rg_video_v2) has no campaign_id field: the
-- F4 contract rejects one, and the campaign comes from the trusted snapshot.
-- The original check required draft.campaign_id, so every real attach was
-- refused and "Auto-edit this video" could never settle (DEV 2026-12-02).
-- The review row already binds the campaign, and the exact draft bytes are
-- bound by canonical_draft_sha256. A draft that does carry campaign_id must
-- still match. Same signature, owner and grants; nothing else changes.
begin;
create or replace function public.feature7_attach_review_draft(p_shop uuid,p_review uuid,p_draft text)
returns boolean language plpgsql security definer set search_path='' as $att$
declare r public.feature7_private_reviews%rowtype; d jsonb; old text;
begin
 if (select auth.jwt())->>'role' is distinct from 'service_role' or p_shop is null or p_review is null
 or p_draft is null or octet_length(p_draft) not between 2 and 96000 then return false; end if;
 select * into r from public.feature7_private_reviews where id=p_review and shop_id=p_shop for update;
 if not found or encode(extensions.digest(convert_to(p_draft,'UTF8'),'sha256'),'hex') is distinct from r.canonical_draft_sha256
 then return false; end if;
 select draft_canonical into old from retail_private.feature7_review_drafts where review_id=p_review;
 if found then return old=p_draft; end if;
 if r.state<>'PENDING' then return false; end if;
 begin d:=p_draft::jsonb; exception when others then return false; end;
 if jsonb_typeof(d) is distinct from 'object' or d->>'shop_id' is distinct from p_shop::text
 or (d ? 'campaign_id' and d->>'campaign_id' is distinct from r.campaign_id::text) then return false; end if;
 insert into retail_private.feature7_review_drafts(review_id,shop_id,draft_canonical) values(p_review,p_shop,p_draft);
 return true;
end $att$;
revoke all on function public.feature7_attach_review_draft(uuid,uuid,text) from public,anon,authenticated,service_role;
grant execute on function public.feature7_attach_review_draft(uuid,uuid,text) to service_role;
commit;
