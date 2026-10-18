import type { ComponentPropsWithoutRef } from "react";

export function Tag({ className = "", ...props }: ComponentPropsWithoutRef<"span">) {
  return <span {...props} className={`ui-tag ${className}`} />;
}
