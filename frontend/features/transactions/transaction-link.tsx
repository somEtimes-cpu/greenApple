"use client";

import Link from "next/link";
import type { ComponentProps } from "react";
import { useNavigationTransition } from "../../lib/navigation-transition";
import { historyCapture } from "./history-motion";

export function TransactionLink({
  transactionId,
  destination = "surface",
  onClick,
  href,
  ...props
}: Omit<ComponentProps<typeof Link>, "href"> & {
  href: string;
  transactionId: string;
  destination?: "surface" | "row";
}) {
  const navigate = useNavigationTransition();
  return (
    <Link
      {...props}
      href={href}
      onClick={(event) => {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
          return;
        onClick?.(event);
        if (event.defaultPrevented || !navigate) return;
        event.preventDefault();
        navigate(
          href,
          undefined,
          historyCapture({ id: transactionId, destination, returnFocus: destination === "row" }),
        );
      }}
    />
  );
}
