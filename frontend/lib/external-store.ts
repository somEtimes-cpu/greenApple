export function createExternalStore<State>(initial: State) {
  const listeners = new Set<() => void>();
  let snapshot = initial;
  return {
    // Silent replacement lets callers finish private cleanup before notifying observers.
    get snapshot() {
      return snapshot;
    },
    set snapshot(next: State) {
      snapshot = next;
    },
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    publish(next: State = snapshot) {
      snapshot = next;
      for (const listener of listeners) listener();
    },
  };
}
