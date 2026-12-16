// A message panel for loading, empty and error states.
// tone is 'neutral' or 'error'. children can hold extra text or buttons.
export default function StatusMessage({ title, tone = 'neutral', children }) {
  // role="alert" makes screen readers announce errors as soon as they appear.
  const role = tone === 'error' ? 'alert' : 'status';
  return (
    <div className={`status-message status-message--${tone}`} role={role}>
      <p className="status-message__title">{title}</p>
      {children}
    </div>
  );
}
