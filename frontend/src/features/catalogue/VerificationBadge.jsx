// Says whether a piece of information is verified in game or reported by
// MetaForge. The backend decides which; unavailable information has no badge,
// because it is already shown as "Data unavailable".
const BADGES = {
  verified: { label: 'Verified in-game', className: 'badge badge--verified' },
  community: { label: 'Community sourced — MetaForge', className: 'badge badge--community' },
};

export default function VerificationBadge({ verification }) {
  const badge = BADGES[verification];
  if (!badge) {
    return null;
  }
  return <span className={badge.className}>{badge.label}</span>;
}
