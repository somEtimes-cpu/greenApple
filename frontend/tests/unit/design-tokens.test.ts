import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "vitest";

const css = readFileSync(resolve(__dirname, "../../app/globals.css"), "utf8");
const root = css
  .slice(css.indexOf(":root {"), css.indexOf("}", css.indexOf(":root {")))
  .toLowerCase();

test.each([
  ["--canvas", "#efeae0"],
  ["--card", "#fbf8f2"],
  ["--surface", "#ffffff"],
  ["--sunken", "#e6dfd2"],
  ["--line", "#e2dacb"],
  ["--ink", "#1e1b16"],
  ["--ink-muted", "#6a6257"],
  ["--walnut", "#7a5a3f"],
  ["--in", "#3f6b2a"],
  ["--leaf", "#7fb24a"],
  ["--leaf-soft", "#dce8c8"],
  ["--leaf-ink", "oklch(31% 0.072 137)"],
  ["--instrument", "#16181a"],
  ["--instrument-ink", "#f2ede3"],
  ["--instrument-label", "#a8b0a0"],
  ["--instrument-glow", "#9ccb6b"],
  ["--danger", "#a33a28"],
])("token %s is %s", (name, value) => expect(root).toContain(`${name}: ${value};`));

test("light and dark from the system, system font, no removed tokens", () => {
  expect(root).toContain("color-scheme: light dark;");
  // Appearance follows the system; there is no in-app theme switch.
  expect(css).toMatch(/prefers-color-scheme:\s*dark/);
  expect(css).not.toContain('[data-theme="dark"]');
  expect(css).not.toMatch(
    /var\(--(bg|surface-sunken|accent|accent-soft|accent-ink|line-strong|ink-faint|out|font-geist)\)/,
  );
  expect(root).toContain("-apple-system");
});

test("glass turns solid for reduced transparency", () => {
  const block = css.slice(css.indexOf("prefers-reduced-transparency"));
  expect(block).toMatch(/\.glass[\s\S]*backdrop-filter:\s*none/);
  expect(block).toContain(".glass-strong");
  expect(block).toContain("background: var(--card)");
  expect(css).toMatch(/\.glass\s*\{[\s\S]*backdrop-filter:\s*blur\(16px\) saturate\(150%\)/);
});
