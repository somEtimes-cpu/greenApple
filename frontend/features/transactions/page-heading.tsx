"use client";
import { useEffect, useRef, type ReactNode } from "react";
export function TransactionHeading({ id, children }: { id?: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
  }, []);
  return (
    <div className="page-title">
      <h1 id={id} ref={heading} tabIndex={-1}>
        {children}
      </h1>
    </div>
  );
}
