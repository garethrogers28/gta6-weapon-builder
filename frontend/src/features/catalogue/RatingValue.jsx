// Shows one rating value from the API.
//
// A "value" rating is the exact text the game shows, or a number the backend
// calculated from verified evidence. "bar" and "unavailable" ratings have no
// number, so their text describes what the game shows instead, and is styled
// differently from a real value.
export default function RatingValue({ value, showScale = true }) {
  if (value.presentation !== 'value') {
    return <span className="rating__description">{value.display_text}</span>;
  }

  // When sources disagree, the backend leaves out the number and scale, so
  // only the disagreement is shown. "Scale not verified" would be misleading
  // when the sources agree on a verified scale but record different numbers.
  let scaleNote;
  if (!value.numbers_and_scales_agree) {
    scaleNote = <span className="tag tag--warning">Sources record different numbers or scales</span>;
  } else if (value.scale_verified) {
    scaleNote = showScale && <span className="rating__scale">Scale: {value.scale_description}</span>;
  } else {
    scaleNote = <span className="tag tag--warning">Scale not verified</span>;
  }

  return (
    <span className="rating__shown">
      <span className="rating__value">{value.display_text}</span>
      {scaleNote}
    </span>
  );
}
