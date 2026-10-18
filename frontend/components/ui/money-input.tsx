import { forwardRef, type ComponentPropsWithoutRef } from "react";
import { Input } from "./field";

export const MoneyInput = forwardRef<HTMLInputElement, Omit<ComponentPropsWithoutRef<"input">, "type" | "inputMode">>(function MoneyInput({ className = "", ...props }, ref) {
  return <Input {...props} ref={ref} type="text" inputMode="decimal" className={`ui-money-input ${className}`} />;
});
