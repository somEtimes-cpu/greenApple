import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

// Motion goes through the tokens in lib/motion.ts and globals.css, never inline values.
const hardcodedMotion = [
  /cubic-bezier\s*\(/i,
  /\b(?:transition|animation)(?:-(?:duration|delay))?\s*:[^;}]*?(?:\d*\.)?\d+(?:ms|s)\b/i,
  /\b(?:duration|delay|animationDuration|animationDelay|transitionDuration|transitionDelay)\s*:\s*["']?(?:\d*\.)?\d+/,
];
// Timers here are for polling, request deadlines and the navigation watchdog, not movement.
const timerFiles = new Set([
  "features/evidence/controller.ts",
  "features/evidence/provider.tsx",
  "features/exports/export-action.tsx",
  "features/transactions/workspace.tsx",
  "lib/api.ts",
  "lib/auth/session.ts",
  "lib/navigation-transition.tsx",
]);

const sources = execFileSync("git", ["ls-files", "app", "features", "components", "lib"], {
  encoding: "utf8",
})
  .split("\n")
  .filter((file) => /\.(tsx?|css)$/.test(file));
const code = (file: string) =>
  readFileSync(file, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/\/\/[^\n]*/g, "");

test.each(sources)("%s uses motion tokens only", (file) => {
  const source = code(file);
  expect(hardcodedMotion.filter((pattern) => pattern.test(source))).toEqual([]);
  if (!timerFiles.has(file)) expect(source).not.toMatch(/\bset(?:Timeout|Interval)\s*\(/);
});

test.each(sources.filter((file) => file.endsWith(".css")))("%s honours reduced motion", (file) => {
  const source = code(file);
  if (/\b(?:transition|animation)\s*:/.test(source))
    expect(source).toContain("prefers-reduced-motion: reduce");
});
