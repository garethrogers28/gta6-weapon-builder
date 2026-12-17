// Labels for an attachment's individual compatibility status, as sent by the API.
export const COMPATIBILITY_LABELS = {
  confirmed: 'Confirmed compatible',
  community: 'Community-reported compatible',
  unverified: 'Compatibility not verified',
  unknown: 'Compatibility unknown',
  incompatible: 'Not compatible',
  conflicting_evidence: 'Conflicting evidence',
};

// Tag styles, so community-reported compatibility looks different from confirmed.
export const COMPATIBILITY_TONES = {
  confirmed: 'confirmed',
  community: 'community',
};
