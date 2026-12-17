import UnavailableNotice from './UnavailableNotice.jsx';
import WeaponImage from './WeaponImage.jsx';

// One weapon in the catalogue grid. The whole card is a button that opens
// the weapon's details.
export default function WeaponCard({ weapon, onSelect }) {
  const { name, category, main_image: mainImage } = weapon;

  return (
    <li className="weapon-grid__item">
      <button type="button" className="weapon-card" onClick={() => onSelect(weapon.id)}>
        {/* The name is already the card's text, so the image needs no description of its own. */}
        <WeaponImage image={mainImage.value} unavailableReason={mainImage.reason} altText="" />
        <span className="weapon-card__body">
          <span className="weapon-card__name">
            {name.available ? name.value : <UnavailableNotice field="Name" reason={name.reason} />}
          </span>
          <span className="weapon-card__category">
            {category.available ? (
              category.value.name
            ) : (
              <UnavailableNotice field="Category" reason={category.reason} />
            )}
          </span>
          {mainImage.value?.attribution && (
            <span className="image-credit">
              Credit: {mainImage.value.attribution}{!mainImage.value.attribution_verified && ' (unverified)'}
            </span>
          )}
          <span className="weapon-card__action">View details <span aria-hidden="true">→</span></span>
        </span>
      </button>
    </li>
  );
}
