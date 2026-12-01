/** Where Supabase sends the browser back after Google. Listed in the Supabase redirect allowlist. */
export const OAUTH_CALLBACK_PATH = "/auth/callback";

export type OAuthFailure = "oauth_failed" | "oauth_not_invited";
export type OAuthCallback = Readonly<{ code: string }> | Readonly<{ failure: OAuthFailure }>;

/**
 * Reads Supabase's redirect back to the app. Success carries a one-time PKCE code in the
 * query; failures carry `error`, `error_code` and `error_description` in the query and
 * the fragment. Only the code and a known `error_code` are trusted, never the description.
 */
export function readOAuthCallback(href: string): OAuthCallback {
  const url = new URL(href);
  const fragment = new URLSearchParams(url.hash.slice(1));
  const read = (name: string) => url.searchParams.get(name) ?? fragment.get(name);
  const code = url.searchParams.get("code");
  if (!read("error") && code && /^[A-Za-z0-9_-]{1,512}$/.test(code)) return { code };
  // Sign-ups are off in Supabase and this Google email has no account there.
  if (read("error_code") === "signup_disabled") return { failure: "oauth_not_invited" };
  return { failure: "oauth_failed" };
}
