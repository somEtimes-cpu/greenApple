export function violations(source: string) {
  const executable = source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/[^\n]*/g, "");
  return [
    /cubic-bezier\s*\(/i,
    /\b(?:transition|animation)(?:-(?:duration|delay))?\s*:[^;}]*?(?:\d*\.)?\d+(?:ms|s)\b/i,
    /\b(?:duration|delay|animationDuration|animationDelay|transitionDuration|transitionDelay)\s*:\s*["']?(?:\d*\.)?\d+/,
    /\bset(?:Timeout|Interval)\s*\(/,
  ].filter((pattern) => pattern.test(executable));
}
