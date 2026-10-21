import { expect, test } from "./auth-support";

test("login dot field animates and stops for reduced motion", async ({ page }) => {
  await page.goto("/login");
  const grid = page.locator(".dot-field-grid");
  expect(await grid.evaluate((el) => getComputedStyle(el).animationName)).not.toBe("none");
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await grid.evaluate((el) => getComputedStyle(el).animationName)).toBe("none");
  const animations = await page
    .locator(".dot-field *")
    .evaluateAll((elements) => elements.map((el) => getComputedStyle(el).animationName));
  expect(animations.every((name) => name === "none")).toBe(true);
});

test("keyboard focus on the espresso Sign in pill is visible outside the fill", async ({
  page,
}) => {
  await page.goto("/login");
  await page.getByLabel("Password").focus();
  await page.keyboard.press("Tab");
  const button = page.getByRole("button", { name: "Sign in", exact: true });
  await expect(button).toBeFocused();
  const style = await button.evaluate((el) => {
    const computed = getComputedStyle(el);
    return {
      outlineStyle: computed.outlineStyle,
      outlineWidth: computed.outlineWidth,
      outlineOffset: computed.outlineOffset,
    };
  });
  expect(style.outlineStyle).toBe("solid");
  expect(parseFloat(style.outlineWidth)).toBeGreaterThanOrEqual(2);
  expect(parseFloat(style.outlineOffset)).toBeGreaterThanOrEqual(2);
});
