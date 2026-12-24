import React from "react";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyComponent = React.ComponentType<any>;

const failedLoaders = new Set<() => void>();

/**
 * Clears cached lazy components whose dynamic import previously failed so the next render
 * (for example after clicking "Try again" or returning to the tab) retries the chunk fetch.
 */
export function resetFailedLazyLoads(): void {
  for (const reset of Array.from(failedLoaders)) {
    failedLoaders.delete(reset);
    reset();
  }
}

/**
 * Like React.lazy, but tracks failed dynamic imports so an error boundary retry or route change
 * can clear the rejected cache and fetch the chunk cleanly once the server is reachable again.
 */
export function lazyWithRetry<T extends AnyComponent>(
  loader: () => Promise<{ default: T }>
): React.FC<React.ComponentProps<T>> {
  let current: React.LazyExoticComponent<T> | null = null;
  const reset = () => {
    current = null;
  };
  const getLazy = () => {
    if (!current) {
      current = React.lazy(() =>
        loader().catch((err) => {
          failedLoaders.add(reset);
          throw err;
        })
      );
    }
    return current;
  };
  return function RetryableLazy(props: React.ComponentProps<T>) {
    const Comp = getLazy();
    return React.createElement(Comp, props);
  };
}
