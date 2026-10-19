import type { FullResult, Reporter, TestResult } from "@playwright/test/reporter";

// Counts and sanitized source locations only: no titles, request values, raw
// errors, code frames or DOM output.
export default class SafeReporter implements Reporter {
  private counts: Record<string, number> = {};
  onTestEnd(_test: unknown, result: TestResult) {
    this.counts[result.status] = (this.counts[result.status] ?? 0) + 1;
    const marker = result.error?.value;
    if (
      typeof marker === "string" &&
      /^browser_acceptance_failed(?: at [a-z-]+\.spec\.ts:\d+)? presentation=-?\d+ assertion=(?:failed|ambiguous_locator|scalar_(?:true|false|[0-9]+)_(?:true|false|[0-9]+))$/.test(
        marker,
      )
    )
      process.stderr.write(`${marker}\n`);
  }
  onError() {
    process.stderr.write("browser_runner_failed\n");
  }
  onEnd(result: FullResult) {
    process.stdout.write(`Browser acceptance: ${result.status}; ${JSON.stringify(this.counts)}\n`);
  }
}
