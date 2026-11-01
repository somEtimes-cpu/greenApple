import type { FullConfig, Suite, TestCase, TestResult, TestStep } from "@playwright/test/reporter";
import { afterEach, expect, test, vi } from "vitest";
import config from "../../playwright.smoke.config";
import SmokeReporter from "../smoke/reporter";

afterEach(() => vi.restoreAllMocks());

test("smoke remains serial with no server, retries, sessions or diagnostic artifacts", () => {
  expect(config.workers).toBe(1);
  expect(config.fullyParallel).toBe(false);
  expect(config.retries).toBe(0);
  expect(config.webServer).toBeUndefined();
  expect(config.preserveOutput).toBe("never");
  expect(config.use).toMatchObject({ trace: "off", screenshot: "off", video: "off" });
  expect(config.use?.storageState).toBeUndefined();
  expect(config.projects?.map((project) => project.name)).toEqual(["desktop", "mobile"]);
});

test("smoke reporter exposes fixed step names only even with payload-bearing failures", () => {
  const stdout = vi.spyOn(process.stdout, "write").mockImplementation(() => true);
  const stderr = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
  const reporter = new SmokeReporter();
  const entry = { id: "private-sentinel", title: "private-sentinel" } as TestCase;
  const result = {
    status: "failed",
    error: { message: "private-sentinel" },
    stdout: ["private-sentinel"],
  } as TestResult;
  reporter.onStepEnd(entry, result, {
    category: "test.step",
    title: "proposal",
    error: { message: "private-sentinel" },
  } as TestStep);
  reporter.onTestEnd(entry, result);
  reporter.onStdOut();
  reporter.onStdErr();
  reporter.onError();
  expect(stdout.mock.calls).toEqual([["FAIL proposal\n"]]);
  expect(stderr.mock.calls).toEqual([["FAIL setup\n"]]);
  reporter.onStepEnd(entry, result, {
    category: "test.step",
    title: "private-sentinel",
    error: { message: "private-sentinel" },
  } as TestStep);
  reporter.onTestEnd(entry, result);
  expect(stdout.mock.calls.at(-1)).toEqual(["FAIL setup\n"]);
});

test("smoke discovery does not echo untrusted titles", () => {
  vi.spyOn(process, "argv", "get").mockReturnValue(["--list"]);
  const stdout = vi.spyOn(process.stdout, "write").mockImplementation(() => true);
  new SmokeReporter().onBegin(
    {} as FullConfig,
    {
      allTests: () => [{ title: "login" }, { title: "private-sentinel" }],
    } as unknown as Suite,
  );
  expect(stdout.mock.calls).toEqual([["login\n"], ["setup\n"]]);
});
