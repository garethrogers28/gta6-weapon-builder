// Only http and https addresses are used as links or image sources. A stored
// value such as "javascript:..." must never become something the user can click.
export function isWebAddress(text) {
  try {
    const url = new URL(text);
    return url.protocol === 'http:' || url.protocol === 'https:';
  } catch {
    return false;
  }
}
