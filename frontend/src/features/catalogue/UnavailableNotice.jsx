// Shown wherever the API reports that information is unavailable. It is styled
// differently from real values, so it can never be mistaken for a zero.
// field names the missing information when the surrounding layout does not.
export default function UnavailableNotice({ reason, field }) {
  return (
    <span className="unavailable">
      <span className="unavailable__label">{field ? `${field}: Data unavailable` : 'Data unavailable'}</span>
      {reason && <span className="unavailable__reason">{reason}</span>}
    </span>
  );
}
