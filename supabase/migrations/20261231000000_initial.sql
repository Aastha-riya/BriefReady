-- BriefReady 3.0 schema. Run first, once, in the Supabase SQL editor.
create table profiles (
  id uuid primary key references auth.users on delete cascade,
  full_name text not null default '', org_name text,
  data jsonb not null default '{}',            -- professional details and preferences
  updated_at timestamptz not null default now());

create table projects (
  id bigint generated always as identity primary key,
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  legacy_id bigint,                            -- id in the old SQLite file
  name text not null check (char_length(name) between 1 and 100),
  status text not null default 'Draft' check (status in ('Draft','Under Review','Approved','Completed')),
  data jsonb not null default '{}',            -- description, request, checklist, review draft
  created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
  unique (user_id, legacy_id));
create index on projects (user_id, updated_at desc);

create table versions (
  id bigint generated always as identity primary key,
  project_id bigint not null references projects on delete cascade,
  version_number int not null, analysis_json jsonb not null, tasks_json jsonb not null default '[]',
  change_summary text not null default '', scope_frozen boolean not null default false,
  created_at timestamptz not null default now(),
  unique (project_id, version_number), unique (project_id, id));

create table change_history (
  id bigint generated always as identity primary key,
  project_id bigint not null references projects on delete cascade, version_id bigint not null,
  version_number int not null, summary text not null default '',
  added_ids jsonb not null default '[]', modified_ids jsonb not null default '[]',
  removed_ids jsonb not null default '[]', "timestamp" timestamptz not null default now(),
  foreign key (project_id, version_id) references versions (project_id, id) on delete cascade);

create table decision_records (
  id bigint generated always as identity primary key,
  project_id bigint not null references projects on delete cascade,
  kind text not null, requirement_id text not null, analyst text not null default '',
  reason text not null default '', "timestamp" timestamptz not null default now());

create table change_requests (
  id bigint generated always as identity primary key,
  project_id bigint not null references projects on delete cascade, frozen_version_id bigint not null,
  description text not null, category text not null default '',
  "timestamp" timestamptz not null default now(),
  foreign key (project_id, frozen_version_id) references versions (project_id, id) on delete cascade);

create table iris_chats (
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  project_id bigint references projects on delete cascade,   -- null = general chat
  messages jsonb not null default '[]',
  unique nulls not distinct (user_id, project_id));

-- Row Level Security: signed-in users reach only their own rows.
alter table profiles enable row level security;
create policy own on profiles to authenticated using (id = auth.uid()) with check (id = auth.uid());
alter table projects enable row level security;
create policy own on projects to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());
alter table iris_chats enable row level security;
create policy own on iris_chats to authenticated using (user_id = auth.uid())
  with check (user_id = auth.uid() and
              (project_id is null or exists (select 1 from projects p where p.id = project_id and p.user_id = auth.uid())));
do $$
declare t text;
begin
  foreach t in array array['versions','change_history','decision_records','change_requests'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy own on %I to authenticated
      using (exists (select 1 from projects p where p.id = project_id and p.user_id = auth.uid()))
      with check (exists (select 1 from projects p where p.id = project_id and p.user_id = auth.uid()))', t);
  end loop;
end $$;

grant select, insert, update, delete on
  profiles, projects, versions, change_history, decision_records, change_requests, iris_chats to authenticated;
