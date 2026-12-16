import StatusMessage from './StatusMessage.jsx';

// The message shown when a request fails. It tells the user whether the
// backend could not be reached or answered with an error.
export default function RequestError({ error, onRetry }) {
  let title = 'The request failed';
  if (error.backendUnavailable) {
    title = 'Backend unavailable';
  }

  return (
    <StatusMessage tone="error" title={title}>
      <p>{error.message}</p>
      <button type="button" className="button" onClick={onRetry}>
        Try again
      </button>
    </StatusMessage>
  );
}
