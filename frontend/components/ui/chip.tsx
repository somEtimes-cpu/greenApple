import type { ComponentPropsWithoutRef } from "react";

export function Chip({
  tone = "leaf",
  className = "",
  ...props
}: ComponentPropsWithoutRef<"span"> & { tone?: "leaf" | "neutral" }) {
  return <span {...props} className={`ui-chip ui-chip-${tone} ${className}`} />;
}
