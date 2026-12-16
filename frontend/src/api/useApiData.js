import { useEffect, useState } from 'react';

// Loads data from the API and tracks whether it is loading, loaded or failed.
//
// loadData receives an AbortSignal and returns a promise. It runs again
// whenever a value in dependencies changes, and when retry() is called.
// Cancelling the previous request stops a slow, out-of-date response from
// replacing a newer one, for example after the user changes a filter.
export function useApiData(loadData, dependencies) {
  const [result, setResult] = useState({ status: 'loading', data: null, error: null });
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setResult({ status: 'loading', data: null, error: null });

    loadData(controller.signal)
      .then((data) => {
        // A response can finish arriving just as it is cancelled, so it is
        // checked again here before it is shown.
        if (!controller.signal.aborted) {
          setResult({ status: 'success', data, error: null });
        }
      })
      .catch((error) => {
        if (error.name !== 'AbortError' && !controller.signal.aborted) {
          setResult({ status: 'error', data: null, error });
        }
      });

    return () => controller.abort();
    // loadData is a new function on every render, so it is deliberately not a
    // dependency. The caller lists the values it uses instead.
  }, [...dependencies, retryCount]);

  function retry() {
    setRetryCount((count) => count + 1);
  }

  return { ...result, retry };
}
