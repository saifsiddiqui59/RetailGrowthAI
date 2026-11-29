-- Disposable mandatory SQL CI: reuse full accepted F4 fixture, including credit hooks.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as credit_disposable \gset
\if :credit_disposable
\else
  select 1/0;
\endif
select to_regclass('retail_private.credit_controls') is not null as feature1_credit_ready \gset
\if :feature1_credit_ready
\else
  \ir ../../supabase/candidates/feature1_credit_pilot_20261129.sql
\endif
select to_regclass('public.feature4_creative_plans') is null as feature4_fresh \gset
\if :feature4_fresh
  \ir feature4_reviewed_direction_negative.sql
  \ir feature4_cpu_render_jobs_negative.sql
\else
  select 1/0; -- no re-use of an unexpected partially installed fixture
\endif
