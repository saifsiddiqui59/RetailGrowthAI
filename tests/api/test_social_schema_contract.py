"""Part 2 migration contract checks; actual RLS live checks still require disposable SQL CI."""
from pathlib import Path
M = (Path(__file__).resolve().parents[2]/"supabase/part2/pending/20261023190000_p2_social_foundation.sql").read_text()

def test_public_rows_read_only_for_authenticated_users():
    assert "grant select on public.social_accounts,public.social_publish_jobs,public.social_publish_audit" in M
    assert "grant all on public.social_accounts,public.social_publish_jobs,public.social_publish_audit\n  to service_role" in M
    assert "retail_private.has_role(shop_id,array['OWNER','EDITOR','VIEWER'])" in M
    assert M.count("enable row level security") == 7

def test_credential_ciphertext_stays_private_and_no_old_migration_rewrites():
    assert "retail_private.social_account_credentials" in M
    assert "access_token_ciphertext bytea" in M
    assert "refresh_token_ciphertext bytea" in M
    assert "revoke all on retail_private.social_account_credentials" in M
    assert "alter table public.shop_subscriptions" not in M
    assert "drop table" not in M.lower()

def test_publish_is_review_gated_and_idempotent():
    assert "approved_content_sha256" in M
    assert "unique(shop_id,social_account_id,idempotency_key)" in M
    assert "social_publish_quota_ledger" in M
    assert "check (status <> 'PUBLISHED' or remote_post_id is not null)" in M

def test_provider_account_and_revision_are_database_bound():
    assert "unique(shop_id,id,provider)" in M
    assert "foreign key(shop_id,social_account_id,provider)" in M
    assert "revision integer not null default 1 check(revision > 0)" in M
    assert "provider text not null check(provider in ('instagram','facebook','linkedin','youtube'))" in M

def test_text_worker_never_selects_or_claims_video_provider_jobs():
    q = (Path(__file__).resolve().parents[2] /
         "supabase/part2/pending/20261023190300_p2_social_dispatch_claims.sql").read_text()
    assert "where j.provider in ('facebook','linkedin')" in q
    assert "create function public.p2_claim_social_text_publish(p_job uuid)" in q
    assert "v_provider not in ('facebook','linkedin')" in q
    assert "from public.social_publish_jobs j where j.id=p_job for update" in q
    assert "return public.p2_claim_social_publish(p_job);" in q
    assert "revoke all on function public.p2_claim_social_text_publish(uuid)" in q
    assert "grant execute on function public.p2_claim_social_text_publish(uuid)" in q
    source = (Path(__file__).resolve().parents[2] /
              "azure-functions/campaign-api/social_publishing/social_worker_repository.py").read_text()
    assert '"p2_claim_social_text_publish"' in source
    assert '"p2_claim_social_publish"' not in source
