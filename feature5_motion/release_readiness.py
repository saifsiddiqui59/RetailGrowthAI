"""Read-only F5 release catalog check for a reviewed operator connection.

No DDL, credentials, workflow dispatch, job enqueue, provider or GPU access.
This supplements, not replaces, the existing exact bundle/history/backup guards.
Do not give the runtime worker access to migration history to run this check.
"""
from __future__ import annotations

RECEIPTS = (
    ("20261130150000", "feature7_private_video_review_release_bundle"),
    ("20261130160000", "credit_pilot_feature57_release_bundle"),
    ("20261201160000", "feature5_motion_status_release_bundle"),
)
# Fixed SQL; oid lookups safely return NULL for absent objects. No user input.
CATALOG_SQL = """
with objects as (
  select to_regclass('retail_private.feature57_jobs') as jobs,
         to_regclass('retail_private.feature5_native_intents') as intents,
         to_regprocedure('public.feature5_motion_jobs(uuid,integer)') as status_rpc,
         to_regprocedure('retail_private.feature5_current_claim(uuid,uuid,uuid,text)') as claim_rpc,
         to_regprocedure('retail_private.feature5_record_submission(uuid,uuid,uuid,text)') as submit_rpc,
         to_regprocedure('retail_private.feature5_record_import(uuid,uuid,uuid,text,text,text)') as import_rpc,
         to_regprocedure('retail_private.feature5_settle_private(uuid,uuid,uuid,text,uuid,text,bigint,text)') as settle_rpc,
         to_regprocedure('retail_private.feature5_finish_error(uuid,uuid,uuid,text,text,text)') as error_rpc
), receipts as (
  select
    exists(select 1 from supabase_migrations.schema_migrations where version='20261130150000' and name='feature7_private_video_review_release_bundle') as f7,
    exists(select 1 from supabase_migrations.schema_migrations where version='20261130160000' and name='credit_pilot_feature57_release_bundle') as credit,
    exists(select 1 from supabase_migrations.schema_migrations where version='20261201160000' and name='feature5_motion_status_release_bundle') as status
)
select jsonb_build_object(
 'f7_receipt',r.f7, 'credit_receipt',r.credit, 'status_receipt',r.status,
 'private_tables',coalesce(o.jobs is not null and o.intents is not null
   and (select relrowsecurity from pg_class where oid=o.jobs)
   and (select relrowsecurity from pg_class where oid=o.intents)
   and not exists (
      select 1 from unnest(array['anon','authenticated','service_role']) as roles(role_name)
      cross join unnest(array[o.jobs::oid,o.intents::oid]) as tables(table_oid)
      cross join unnest(array['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER']) as privileges(privilege_name)
      where has_table_privilege(roles.role_name,tables.table_oid,privileges.privilege_name)
   ),false),
 'internal_functions',coalesce(o.claim_rpc is not null and o.submit_rpc is not null
   and o.import_rpc is not null and o.settle_rpc is not null and o.error_rpc is not null
   and not exists (
      select 1 from unnest(array['anon','authenticated','service_role']) as roles(role_name)
      cross join unnest(array[o.claim_rpc::oid,o.submit_rpc::oid,o.import_rpc::oid,o.settle_rpc::oid,o.error_rpc::oid]) as functions(function_oid)
      where has_function_privilege(roles.role_name,functions.function_oid,'EXECUTE')
   ),false),
 'status_acl',coalesce(o.status_rpc is not null
   and has_function_privilege('authenticated',o.status_rpc::oid,'EXECUTE')
   and not has_function_privilege('anon',o.status_rpc::oid,'EXECUTE')
   and not has_function_privilege('service_role',o.status_rpc::oid,'EXECUTE'),false),
 'private_media',exists(select 1 from storage.buckets
    where id='retailgrowth-media' and public=false and file_size_limit>=52428800)
) from objects o cross join receipts r;
"""
FACTS = frozenset(("f7_receipt","credit_receipt","status_receipt","private_tables",
                   "internal_functions","status_acl","private_media"))


def evaluate_catalog(facts):
    """Only exact booleans from the fixed operator query are accepted."""
    if type(facts) is not dict or set(facts) != FACTS or any(type(v) is not bool for v in facts.values()):
        raise ValueError("Invalid F5 release catalog")
    facts = dict(facts)
    prerequisites = all(facts[k] for k in ("f7_receipt","credit_receipt","private_tables","internal_functions","private_media"))
    return {"schema":"retailgrowth.f5-catalog-readiness.v1",
            "checks":facts,
            "missing":sorted(k for k,v in facts.items() if not v),
            "status_schema_ready":prerequisites and facts["status_receipt"] and facts["status_acl"],
            "worker_schema_ready":prerequisites,
            "activation_authorized":False, "gpu_authorized":False}


def inspect_catalog(connection_factory):
    """Operator-only, one bounded read-only transaction; never commit anything."""
    if not callable(connection_factory):
        raise ValueError("Reviewed operator connection required")
    conn = connection_factory()
    try:
        if getattr(conn,"autocommit",True) is not False:
            raise ValueError("Explicit read-only transaction required")
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout = '15000ms'")
            cur.execute(CATALOG_SQL)
            row = cur.fetchone()
            if type(row) not in (list,tuple) or len(row) != 1 or cur.fetchone() is not None:
                raise ValueError("Ambiguous F5 release catalog")
            return evaluate_catalog(row[0])
    finally:
        try:
            conn.rollback()
        finally:
            conn.close()
