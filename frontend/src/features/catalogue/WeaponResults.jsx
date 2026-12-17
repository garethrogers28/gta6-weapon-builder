import RequestError from './RequestError.jsx';
import StatusMessage from './StatusMessage.jsx';
import WeaponCard from './WeaponCard.jsx';

// The weapon grid, or a message explaining why there is nothing to show.
export default function WeaponResults({ weapons, hasFilters, onClearFilters, onSelectWeapon }) {
  if (weapons.status === 'loading') {
    return <StatusMessage title="Loading weapons…" />;
  }

  if (weapons.status === 'error') {
    return <RequestError error={weapons.error} onRetry={weapons.retry} />;
  }

  if (weapons.data.length === 0 && hasFilters) {
    return (
      <StatusMessage title="No matching weapons">
        <p>0 matches. Try a shorter name or clear the filters to broaden your search.</p>
        <button type="button" className="button" onClick={onClearFilters}>
          Clear filters
        </button>
      </StatusMessage>
    );
  }

  if (weapons.data.length === 0) {
    return (
      <StatusMessage title="No weapons yet">
        <p>Weapons will appear here once GTA 6 evidence or MetaForge community data has been added to the catalogue.</p>
      </StatusMessage>
    );
  }

  return (
    <>
      <p className="results-count" role="status">
        <strong>{weapons.data.length}</strong> {weapons.data.length === 1 ? 'matching weapon' : 'matching weapons'}
      </p>
      <ul className="weapon-grid">
        {weapons.data.map((weapon) => (
          <WeaponCard key={weapon.id} weapon={weapon} onSelect={onSelectWeapon} />
        ))}
      </ul>
    </>
  );
}
