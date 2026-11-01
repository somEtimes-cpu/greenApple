export function readPublicAuthConfig(): Readonly<{ url: string; publishableKey: string }> {
  const raw = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const publishableKey = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
  let url: URL;
  try {
    url = new URL(raw ?? "");
  } catch {
    throw new Error("auth_configuration_invalid");
  }
  if (process.env.NODE_ENV === "production" && url.protocol !== "https:") {
    throw new Error("auth_configuration_requires_https");
  }
  const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (
    !raw ||
    raw !== raw.trim() ||
    url.username ||
    url.password ||
    raw.includes("?") ||
    raw.includes("#") ||
    url.pathname !== "/" ||
    (url.protocol !== "https:" && !(loopback && url.protocol === "http:")) ||
    !publishableKey ||
    !/^sb_publishable_[A-Za-z0-9_-]+$/.test(publishableKey)
  ) {
    throw new Error("auth_configuration_invalid");
  }
  return Object.freeze({ url: url.origin, publishableKey });
}
