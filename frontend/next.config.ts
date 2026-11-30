import type { NextConfig } from "next";
import { isIP } from "node:net";
import { readPublicAuthConfig } from "./lib/auth/config";

readPublicAuthConfig();
let origin: string;
try {
  const raw = process.env.GREENAPPLE_BACKEND_ORIGIN;
  if (!raw || /[\s?#]/.test(raw)) throw new Error();
  const url = new URL(raw);
  const host = url.hostname.replace(/^\[|\]$/g, "");
  const octets = host.split(".").map(Number);
  const privateHost =
    host === "localhost" ||
    host === "backend" ||
    host === "::1" ||
    (isIP(host) === 4 &&
      (octets[0] === 127 ||
        octets[0] === 10 ||
        (octets[0] === 192 && octets[1] === 168) ||
        (octets[0] === 172 && octets[1] >= 16 && octets[1] <= 31))) ||
    (isIP(host) === 6 && (parseInt(host.split(":")[0], 16) & 0xfe00) === 0xfc00);
  if (
    url.username ||
    url.password ||
    url.pathname !== "/" ||
    (url.protocol !== "https:" && !(url.protocol === "http:" && privateHost))
  )
    throw new Error();
  origin = url.origin;
} catch {
  throw new Error("backend_configuration_invalid");
}

const config: NextConfig = {
  output: "standalone",
  // 100 MiB at 2 Mbit/s plus 60s validation/storage margin; ADR-0015.
  experimental: { proxyTimeout: 8 * 60_000, proxyClientMaxBodySize: 100 * 1024 * 1024 + 64 * 1024 },
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${origin}/api/v1/:path*` }];
  },
};
export default config;
