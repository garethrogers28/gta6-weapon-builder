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
      <StatusMessage title="No weapons match your search or filters">
        <p>Try a different name, or clear the filters to see every listed weapon.</p>
        <button type="button" className="button" onClick={onClearFilters}>
          Clear filters
        </button>
      </StatusMessage>
    );
  }

  if (weapons.data.length === 0) {
    return (
      <StatusMessage title="The catalogue is empty">
        <p>
          No GTA 6 weapons have been added yet. Weapons will appear here once evidence confirming them has been
          reviewed and loaded into the catalogue.
        </p>
      </StatusMessage>
    );
  }

  return (
    <>
      <p className="results-count" role="status">
        {weapons.data.length === 1 ? '1 weapon' : `${weapons.data.length} weapons`}
      </p>
      <ul className="weapon-grid">
        {weapons.data.map((weapon) => (
          <WeaponCard key={weapon.id} weapon={weapon} onSelect={onSelectWeapon} />
        ))}
      </ul>
    </>
  );
}
