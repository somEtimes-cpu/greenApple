import type {
  FullConfig,
  Reporter,
  Suite,
  TestCase,
  TestResult,
  TestStep,
} from "@playwright/test/reporter";

const names = new Set([
  "login",
  "manual transaction",
  "upload, proposal and evidence",
  "reimbursement",
  "reports",
  "upload",
  "processing",
  "proposal",
  "evidence view",
  "cleanup",
  "cash flow",
  "personal spending",
]);
const safe = (name: string) => (names.has(name) ? name : "setup");

export default class SmokeReporter implements Reporter {
  private failures = new Map<string, string>();
  onBegin(_config: FullConfig, suite: Suite) {
    if (process.argv.includes("--list")) {
      for (const test of suite.allTests()) process.stdout.write(`${safe(test.title)}\n`);
    }
  }
  onStepEnd(test: TestCase, _result: TestResult, step: TestStep) {
    if (step.category === "test.step" && step.error) this.failures.set(test.id, safe(step.title));
  }
  onTestEnd(test: TestCase, result: TestResult) {
    const failed = result.status !== "passed" && result.status !== "skipped";
    process.stdout.write(
      `${failed ? "FAIL" : result.status === "passed" ? "PASS" : "SKIP"} ${this.failures.get(test.id) ?? safe(test.title)}\n`,
    );
  }
  onStdOut() {}
  onStdErr() {}
  onError() {
    process.stderr.write("FAIL setup\n");
  }
}
