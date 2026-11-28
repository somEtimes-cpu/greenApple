-- Supabase custom access token hook: adds a top-level `email_verified` claim.
--
-- The backend admits SIGNUP_ALLOWLIST email entries only when the token says
-- `email_verified: true` at the top level. Supabase does not issue that claim by
-- default (only inside user-editable `user_metadata`), so this hook derives it
-- from the server-side `auth.users.email_confirmed_at`.
--
-- Apply in the Supabase SQL editor, then enable it under
-- Authentication -> Hooks -> Custom Access Token -> public.custom_access_token_hook.
create or replace function public.custom_access_token_hook(event jsonb)
returns jsonb
language sql
stable
set search_path = ''
as $$
  select jsonb_set(
    event,
    '{claims,email_verified}',
    to_jsonb(coalesce(
      (select u.email_confirmed_at is not null
         from auth.users u
        where u.id = (event ->> 'user_id')::uuid),
      false
    ))
  )
$$;

grant usage on schema public to supabase_auth_admin;
grant execute on function public.custom_access_token_hook(jsonb) to supabase_auth_admin;
revoke execute on function public.custom_access_token_hook(jsonb) from authenticated, anon, public;
