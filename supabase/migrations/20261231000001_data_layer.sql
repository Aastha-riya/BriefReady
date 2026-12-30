-- Run second. Tightens permissions and adds the atomic operations the API uses.
begin;

alter table profiles add column legacy_id bigint;          -- user id in the old SQLite file

create index on change_history (project_id);
create index on change_history (version_id);
create index on decision_records (project_id);
create index on change_requests (project_id);
create index on change_requests (frozen_version_id);

-- Supabase grants everything on public tables by default. Keep only what the app needs.
revoke all on profiles, projects, versions, change_history, decision_records, change_requests, iris_chats
  from anon, authenticated;
grant select, insert, update on profiles to authenticated;
grant select, insert, update, delete on projects, iris_chats to authenticated;
-- Saved snapshots and audit records are append-only; they go only when their project is deleted.
grant select, insert on versions, change_history, decision_records, change_requests to authenticated;
grant update (scope_frozen) on versions to authenticated;

-- Same rule as the SQLite app: forward moves, or a reset to Draft.
create function check_project_status() returns trigger language plpgsql as $$
declare steps text[] := array['Draft','Under Review','Approved','Completed'];
begin
  if new.status <> 'Draft' and array_position(steps, new.status) < array_position(steps, old.status) then
    raise exception 'Invalid status transition % -> %', old.status, new.status using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger project_status before update of status on projects
  for each row execute function check_project_status();

-- Version, change history and project update succeed or fail together.
create function save_version(
  p_project_id bigint, p_expected_latest int, p_analysis jsonb, p_tasks jsonb, p_change_summary text,
  p_history_summary text, p_added jsonb, p_modified jsonb, p_removed jsonb, p_request text default null)
returns versions language plpgsql security invoker set search_path = public as $$
declare latest int; saved versions;
begin
  perform 1 from projects where id = p_project_id for update;   -- serialises concurrent saves
  if not found then raise exception 'Project not found' using errcode = 'no_data_found'; end if;
  select coalesce(max(version_number), 0) into latest from versions where project_id = p_project_id;
  if latest <> p_expected_latest then
    raise exception 'A newer version was saved' using errcode = 'serialization_failure';
  end if;
  insert into versions (project_id, version_number, analysis_json, tasks_json, change_summary)
    values (p_project_id, latest + 1, p_analysis, p_tasks, p_change_summary) returning * into saved;
  insert into change_history (project_id, version_id, version_number, summary, added_ids, modified_ids, removed_ids)
    values (p_project_id, saved.id, saved.version_number, p_history_summary, p_added, p_modified, p_removed);
  update projects set updated_at = now(),
    data = case when p_request is null then data else data || jsonb_build_object('request', p_request) end
    where id = p_project_id;
  return saved;
end $$;

create function freeze_scope(p_project_id bigint, p_version_id bigint)
returns void language plpgsql security invoker set search_path = public as $$
begin
  update versions set scope_frozen = true where id = p_version_id and project_id = p_project_id;
  if not found then raise exception 'Version not found' using errcode = 'no_data_found'; end if;
  update projects set status = 'Approved', updated_at = now() where id = p_project_id;
end $$;

-- Merge keys into a JSON column without overwriting concurrent changes to other keys.
create function merge_project_data(p_project_id bigint, p_patch jsonb)
returns void language plpgsql security invoker set search_path = public as $$
begin
  update projects set data = data || p_patch, updated_at = now() where id = p_project_id;
  if not found then raise exception 'Project not found' using errcode = 'no_data_found'; end if;
end $$;

create function save_profile(p_full_name text default null, p_org_name text default null, p_data jsonb default '{}')
returns profiles language sql security invoker set search_path = public as $$
  insert into profiles (id, full_name, org_name, data)
    values (auth.uid(), coalesce(p_full_name, ''), nullif(p_org_name, ''), p_data)
  on conflict (id) do update set
    full_name = coalesce(p_full_name, profiles.full_name),
    org_name = case when p_org_name is null then profiles.org_name else nullif(p_org_name, '') end,
    data = profiles.data || p_data,
    updated_at = now()
  returning *;
$$;

revoke execute on function save_version, freeze_scope, merge_project_data, save_profile from public, anon;
grant execute on function save_version, freeze_scope, merge_project_data, save_profile to authenticated;

commit;
