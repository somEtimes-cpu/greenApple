"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { ApiFailure } from "../../lib/api";
import { learnedError } from "./api";

export function usePageData<T>(
  load: (cursor?: string, signal?: AbortSignal) => Promise<T>,
  onRead?: () => void,
) {
  const [cursor, setCursor] = useState<string>();
  const [revision, setRevision] = useState(0);
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const loaded = useEffectEvent(() => onRead?.());
  useEffect(() => {
    let current = true;
    const controller = new AbortController();
    void load(cursor, controller.signal)
      .then((value) => {
        if (current) {
          setData(value);
          loaded();
        }
      })
      .catch((failure: unknown) => {
        if (current && !(failure instanceof ApiFailure && failure.kind === "cancelled"))
          setError(learnedError(failure));
      });
    return () => {
      current = false;
      controller.abort();
    };
  }, [load, cursor, revision]);
  function read(next?: string) {
    setData(null);
    setError("");
    setCursor(next);
    setRevision((value) => value + 1);
  }
  return { data, error, cursor, read };
}
