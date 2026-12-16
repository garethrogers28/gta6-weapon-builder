import { useEffect, useState } from 'react';

// Loads data from the API and tracks whether it is loading, loaded or failed.
//
// loadData receives an AbortSignal and returns a promise. It runs again
// whenever a value in dependencies changes, and when retry() is called.
// Cancelling the previous request stops a slow, out-of-date response from
// replacing a newer one, for example after the user changes a filter.
export function useApiData(loadData, dependencies, enabled = true) {
  const [result, setResult] = useState(null);
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    setResult(null);
    if (!enabled) return;
    const controller = new AbortController();

    loadData(controller.signal)
      .then((data) => {
        // A response can finish arriving just as it is cancelled, so it is
        // checked again here before it is shown.
        if (!controller.signal.aborted) {
          setResult({ status: 'success', data, error: null, dependencies, retryCount });
        }
      })
      .catch((error) => {
        if (error.name !== 'AbortError' && !controller.signal.aborted) {
          setResult({ status: 'error', data: null, error, dependencies, retryCount });
        }
      });

    return () => controller.abort();
    // loadData is a new function on every render, so it is deliberately not a
    // dependency. The caller lists the values it uses instead.
  }, [...dependencies, retryCount, enabled]);

  function retry() {
    setRetryCount((count) => count + 1);
  }

  // Hide the previous result on the first render after a selection changes,
  // before React has run the effect that cancels the previous request.
  const isCurrent = enabled && result?.retryCount === retryCount &&
    dependencies.every((value, index) => Object.is(value, result.dependencies[index]));
  if (!isCurrent) return { status: enabled ? 'loading' : 'idle', data: null, error: null, retry };
  return { status: result.status, data: result.data, error: result.error, retry };
}
