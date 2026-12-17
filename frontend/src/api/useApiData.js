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
    return startRequest(loadData, (outcome) => setResult({ ...outcome, dependencies, retryCount }));
    // loadData is a new function on every render, so it is deliberately not a
    // dependency. The caller lists the values it uses instead.
  }, [...dependencies, retryCount, enabled]);

  function retry() {
    setRetryCount((count) => count + 1);
  }

  if (!isCurrentResult(result, dependencies, retryCount, enabled)) {
    return { status: enabled ? 'loading' : 'idle', data: null, error: null, retry };
  }
  return { status: result.status, data: result.data, error: result.error, retry };
}

// Starts one request and returns a function that cancels it. onSettled is
// never called for a cancelled request, even if its response arrives later.
export function startRequest(loadData, onSettled) {
  const controller = new AbortController();
  loadData(controller.signal)
    .then((data) => {
      // A response can finish arriving just as it is cancelled, so it is
      // checked again here before it is shown.
      if (!controller.signal.aborted) onSettled({ status: 'success', data, error: null });
    })
    .catch((error) => {
      if (error.name !== 'AbortError' && !controller.signal.aborted) {
        onSettled({ status: 'error', data: null, error });
      }
    });
  return () => controller.abort();
}

// A stored result is only shown if it was loaded for the current selection.
// This hides the previous result on the first render after a selection
// changes, before React has run the effect that cancels the previous request.
export function isCurrentResult(result, dependencies, retryCount, enabled) {
  if (!enabled || !result || result.retryCount !== retryCount) return false;
  return dependencies.every((value, index) => Object.is(value, result.dependencies[index]));
}
