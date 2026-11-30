-- Source candidate only; attach after both reviewed F4 CPU and F1 credit schemas.
-- No hosted deployment, no credit activation.
begin;
do $$ begin
 if to_regclass('public.feature4_cpu_render_jobs') is null then raise exception 'F4 CPU schema missing'; end if;
 if not exists(select 1 from pg_catalog.pg_trigger where tgrelid='public.feature4_cpu_render_jobs'::regclass
    and tgname='feature1_credit_cpu_render' and not tgisinternal) then
   execute 'create trigger feature1_credit_cpu_render after insert or update of status on public.feature4_cpu_render_jobs for each row execute function retail_private.credit_job_lifecycle()';
 end if;
end $$;
commit;
