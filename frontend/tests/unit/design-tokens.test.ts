import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "vitest";

const css = readFileSync(resolve(__dirname, "../../app/globals.css"), "utf8");
const swift = readFileSync(resolve(__dirname, "../../../ios/GreenApple/Theme.swift"), "utf8");

function block(start: string) {
  const from = css.indexOf(start);
  return css.slice(from, css.indexOf("}", from)).toLowerCase();
}
const root = block(":root {");
const dark = block("@media (prefers-color-scheme: dark) {\n  :root {");

// The approved palette, light and dark, with the iOS Palette entry that mirrors each token.
const palette: [token: string, swift: string, light: string, dark: string][] = [
  ["--canvas", "canvas", "#f7f8f3", "#121510"],
  ["--card", "card", "#ffffff", "#1c2019"],
  ["--surface", "surface", "#ffffff", "#232820"],
  ["--sunken", "sunken", "#eef0e8", "#272c23"],
  ["--ink", "ink", "#1d201b", "#eef0e8"],
  ["--ink-muted", "inkMuted", "#67635a", "#a9a59b"],
  ["--action", "action", "#3f6e44", "#8cc47f"],
  ["--action-pressed", "actionPressed", "#345c39", "#78b06b"],
  ["--on-action", "onAction", "#ffffff", "#122010"],
  ["--walnut", "walnut", "#b08d6c", "#c6a17e"],
  ["--in", "inflow", "#355a34", "#a8d59c"],
  ["--leaf", "leaf", "#4b7a49", "#8cc47f"],
  ["--on-leaf", "onLeaf", "#ffffff", "#121510"],
  ["--leaf-soft", "leafSoft", "#dbeacb", "#24301f"],
  ["--leaf-ink", "leafInk", "#2c4529", "#dcebcc"],
  ["--band-glow", "bandGlow", "#cfe2b9", "#2c3a27"],
  ["--danger", "danger", "#a33a28", "#f0907c"],
  ["--warn", "warn", "#8a5f10", "#e0b354"],
];

test.each(palette)("token %s matches Palette.%s", (token, name, light, darkValue) => {
  expect(root).toContain(`${token}: ${light};`);
  expect(dark).toContain(`${token}: ${darkValue};`);
  const hex = (value: string) => `0x${value.slice(1).toUpperCase()}`;
  expect(swift).toMatch(
    new RegExp(`static let ${name} = Color\\(light: ${hex(light)}, dark: ${hex(darkValue)}\\b`),
  );
});

test("the figure panel is the light card", () => {
  expect(root).toContain("--instrument: var(--card);");
  expect(root).toContain("--instrument-glow: var(--in);");
});

test("light and dark from the system, system font, no removed tokens", () => {
  expect(root).toContain("color-scheme: light dark;");
  // Appearance follows the system; there is no in-app theme switch.
  expect(css).not.toContain('[data-theme="dark"]');
  expect(css).not.toMatch(
    /var\(--(bg|surface-sunken|accent|accent-soft|accent-ink|line-strong|ink-faint|out|font-geist|glass-top|glass-bottom|silver)\)/,
  );
  expect(root).toContain("-apple-system");
  expect(css).not.toMatch(/cursive|Noteworthy/);
  expect(swift).not.toContain("Noteworthy");
});

test("the frosted figure panel turns opaque for reduced transparency and more contrast", () => {
  expect(css).toMatch(
    /\.instrument-frosted\s*\{[\s\S]*?backdrop-filter:\s*blur\(26px\) saturate\(1\.6\)/,
  );
  expect(css).toMatch(
    /prefers-reduced-transparency: reduce\), \(prefers-contrast: more\) \{\s*\.instrument-frosted \{\s*background-color: var\(--card\);/,
  );
});

test("glass is Liquid Glass with opaque fallbacks", () => {
  expect(css).toMatch(/\.glass\s*\{[\s\S]*?backdrop-filter:\s*blur\(22px\) saturate\(1\.5\)/);
  expect(css).toMatch(/\.glass\s*\{[\s\S]*?-webkit-backdrop-filter:\s*blur\(22px\)/);
  for (const query of [
    "prefers-reduced-transparency: reduce",
    "prefers-contrast: more) {\n  .glass",
  ]) {
    const rule = css.slice(css.indexOf(query));
    expect(rule).toMatch(/\.glass[\s\S]*?background: var\(--card\)[\s\S]*?backdrop-filter:\s*none/);
  }
});
