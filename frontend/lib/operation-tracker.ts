export type Operation<Owner> = Owner & { controller: AbortController };

export function createOperationTracker<Channel extends string, Owner extends object>() {
  const operations = new Map<Channel, Operation<Owner>>();
  function cancel(channel: Channel) {
    operations.get(channel)?.controller.abort();
    operations.delete(channel);
  }
  return {
    begin(channel: Channel, owner: Owner): Operation<Owner> {
      cancel(channel);
      const operation = { ...owner, controller: new AbortController() };
      operations.set(channel, operation);
      return operation;
    },
    current(channel: Channel, operation: Operation<Owner>) {
      // Identity rejects late responses even when the next attempt has the same owner.
      return operations.get(channel) === operation && !operation.controller.signal.aborted;
    },
    has: (channel: Channel) => operations.has(channel),
    cancel,
    cancelAll() {
      for (const operation of operations.values()) operation.controller.abort();
      operations.clear();
    },
    finish(channel: Channel, operation: Operation<Owner>) {
      // An older request's finally block must not remove its replacement.
      if (operations.get(channel) === operation) operations.delete(channel);
    },
  };
}
