-- Run third. A stale save must fail at once. PostgREST can retry errcode 40001
-- (serialization_failure) until the request times out, so raise PT409 (HTTP 409) instead.
do $$
declare body text := pg_get_functiondef('save_version'::regproc);
begin
  if position('serialization_failure' in body) = 0 then
    raise exception 'save_version is not in the expected form';
  end if;
  execute replace(body, '''serialization_failure''', '''PT409''');
end $$;
