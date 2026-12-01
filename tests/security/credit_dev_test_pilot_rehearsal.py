"""Real disposable PostgreSQL pilot acceptance; rollback all fixtures."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts/ops"))
from credit_dev_test_pilot import pilot_sql
from credit_dev_release_readiness import local_env, query
S="fc990000-0000-4000-8000-000000000011"
A="fc990000-0000-4000-8000-000000000001"
J="fc990000-0000-4000-8000-000000000021"
K="fc990000-0000-4000-8000-000000000022"
sql=f"""begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
 values('{A}','00000000-0000-0000-0000-000000000000','authenticated','authenticated','credit-pilot-ci@retailgrowth.test','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','{A}',true);
insert into public.shops(id,owner_user_id,name,slug) values('{S}','{A}','Credit pilot CI','credit-pilot-ci');
reset role;
{pilot_sql(S,A,"enable")}
do $assert$ begin
 if (select balance from retail_private.credit_wallets where shop_id='{S}') is distinct from 1000::bigint then raise exception 'Seed not exact'; end if;
 if retail_private.credit_reserve('{S}','{A}','prompt','{J}',1) is distinct from 2::bigint then raise exception 'Reserve mismatch'; end if;
 if not retail_private.credit_finish('{S}','prompt','{J}',true) then raise exception 'Charge mismatch'; end if;
 if retail_private.credit_reserve('{S}','{A}','poster','{K}',1) is distinct from 5::bigint then raise exception 'Reserve mismatch'; end if;
 if not retail_private.credit_finish('{S}','poster','{K}',false) then raise exception 'Refund mismatch'; end if;
end $assert$;
{pilot_sql(S,A,"enable")}
do $assert$ begin
 if (select balance from retail_private.credit_wallets where shop_id='{S}') is distinct from 998::bigint then raise exception 'Replay reset balance'; end if;
 if exists(select 1 from retail_private.feature57_controls where shop_id='{S}' and enabled) then raise exception 'Native controls enabled'; end if;
end $assert$;
{pilot_sql(S,A,"status")}
{pilot_sql(S,A,"disable")}
do $assert$ begin
 if exists(select 1 from retail_private.credit_controls where shop_id='{S}' and enabled)
 or (select balance from retail_private.credit_wallets where shop_id='{S}') is distinct from 998::bigint
 then raise exception 'Rollback destroyed balance'; end if;
end $assert$;
rollback;"""
print(query(local_env(),sql))
print("PASS: real 1000-credit seed, deduction, refund, replay and disable preserve balance")
