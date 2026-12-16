import { getWeapon } from '../../api/catalogueClient.js';
import { useApiData } from '../../api/useApiData.js';
import EvidenceSources from './EvidenceSources.jsx';
import RequestError from './RequestError.jsx';
import StatusMessage from './StatusMessage.jsx';
import UnavailableNotice from './UnavailableNotice.jsx';
import WeaponImage from './WeaponImage.jsx';

const COMPATIBILITY_LABELS = {
  confirmed: 'Confirmed compatible',
  unverified: 'Compatibility not verified',
  unknown: 'Compatibility unknown',
  incompatible: 'Not compatible',
  conflicting_evidence: 'Conflicting evidence',
};

function ImageCredit({ image }) {
  if (!image.attribution) {
    return null;
  }
  return (
    <figcaption className="image-credit">
      Credit: {image.attribution}
      {!image.attribution_verified && <span className="tag tag--warning">Credit not verified</span>}
    </figcaption>
  );
}

function ImageSources({ image }) {
  return (
    <>
      <EvidenceSources sources={[image.image_evidence]} label="Image source" />
      <EvidenceSources sources={[image.permission_evidence]} label="Permission to use" />
      {image.permission_terms && <p className="small-print">Usage terms: {image.permission_terms}</p>}
    </>
  );
}

function RatingValue({ value }) {
  // A "value" rating is the exact text the game shows. "bar" and
  // "unavailable" ratings have no number, so their text describes what the
  // game shows instead, and is styled differently from a real value.
  if (value.presentation !== 'value') {
    return <span className="rating__description">{value.display_text}</span>;
  }

  return (
    <span className="rating__shown">
      <span className="rating__value">{value.display_text}</span>
      {!value.scales_agree && <span className="tag tag--warning">Sources record different scales</span>}
      {value.scale_verified ? (
        <span className="rating__scale">Scale: {value.scale_description}</span>
      ) : (
        <span className="tag tag--warning">Scale not verified</span>
      )}
    </span>
  );
}

function BaseRatings({ ratings }) {
  if (ratings.length === 0) {
    return <p className="muted">No verified stats are recorded for this weapon.</p>;
  }

  return (
    <ul className="ratings">
      {ratings.map((rating) => (
        <li key={rating.stat_id} className="ratings__item">
          <span className="ratings__name">{rating.stat_name}</span>
          <span className="ratings__result">
            {rating.available ? <RatingValue value={rating.value} /> : <UnavailableNotice reason={rating.reason} />}
          </span>
          <EvidenceSources sources={rating.evidence} />
        </li>
      ))}
    </ul>
  );
}

function Attachments({ attachments }) {
  if (attachments.length === 0) {
    return <p className="muted">No verified attachments are recorded for this weapon.</p>;
  }

  return (
    <ul className="attachments">
      {attachments.map((attachment) => (
        <li key={attachment.attachment_id} className="attachments__item">
          <span className="attachments__name">{attachment.name}</span>
          <span className={`tag tag--${attachment.selectable ? 'confirmed' : 'muted'}`}>
            {COMPATIBILITY_LABELS[attachment.compatibility] || attachment.compatibility}
          </span>
          {attachment.reason && <span className="attachments__reason">{attachment.reason}</span>}
          <EvidenceSources sources={attachment.name_evidence} label="Name sources" />
          <EvidenceSources sources={attachment.compatibility_evidence} label="Compatibility sources" />
        </li>
      ))}
    </ul>
  );
}

function WeaponDetailContent({ weapon, scopeDescription }) {
  const { name, category, main_image: mainImage } = weapon;
  const otherImages = weapon.images.filter((image) => !image.is_main);
  const imageAltText = name.available ? name.value : 'Weapon image';

  return (
    <article className="weapon-detail">
      <header className="weapon-detail__header">
        <p className="eyebrow">Showing information for {scopeDescription}</p>
        <h2 className="weapon-detail__name">
          {name.available ? name.value : <UnavailableNotice field="Name" reason={name.reason} />}
        </h2>
        <EvidenceSources sources={name.evidence} label="Name sources" />
        <p className="weapon-detail__category">
          <span className="field-label">Category</span>
          {category.available ? category.value.name : <UnavailableNotice reason={category.reason} />}
        </p>
        <EvidenceSources sources={category.evidence} label="Category sources" />
      </header>

      <div className="weapon-detail__layout">
        <section className="panel" aria-labelledby="weapon-image-heading">
          <h3 id="weapon-image-heading">Image</h3>
          <figure className="weapon-detail__figure">
            <WeaponImage image={mainImage.value} unavailableReason={mainImage.reason} altText={imageAltText} />
            {mainImage.value && <ImageCredit image={mainImage.value} />}
          </figure>
          {mainImage.value && <ImageSources image={mainImage.value} />}
        </section>

        <section className="panel" aria-labelledby="weapon-confirmed-heading">
          <h3 id="weapon-confirmed-heading">Why this weapon is listed</h3>
          <p className="muted">
            A weapon is listed only when verified evidence shows it appears in GTA 6 and is a base weapon rather
            than a variant.
          </p>
          <EvidenceSources sources={weapon.appearance_evidence} label="Appears in GTA 6" />
          <EvidenceSources sources={weapon.base_weapon_evidence} label="Is a base weapon" />
        </section>
      </div>

      <section className="panel" aria-labelledby="weapon-stats-heading">
        <h3 id="weapon-stats-heading">Base stats</h3>
        <p className="muted">Values are shown exactly as the game displays them.</p>
        <BaseRatings ratings={weapon.base_ratings} />
      </section>

      <section className="panel" aria-labelledby="weapon-attachments-heading">
        <h3 id="weapon-attachments-heading">Attachments</h3>
        <p className="muted">Selecting attachments will be possible once the builder is added.</p>
        <Attachments attachments={weapon.attachments} />
      </section>

      {otherImages.length > 0 && (
        <section className="panel" aria-labelledby="weapon-more-images-heading">
          <h3 id="weapon-more-images-heading">More images</h3>
          <ul className="image-gallery">
            {otherImages.map((image) => (
              <li key={image.id}>
                <figure className="weapon-detail__figure">
                  <WeaponImage image={image} altText={imageAltText} />
                  <ImageCredit image={image} />
                </figure>
                <ImageSources image={image} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}

export default function WeaponDetail({ weaponId, versionId, platformId, scopeDescription, onBack }) {
  const weapon = useApiData(
    (signal) => getWeapon(weaponId, { versionId, platformId }, signal),
    [weaponId, versionId, platformId],
  );

  let content;
  if (weapon.status === 'loading') {
    content = <StatusMessage title="Loading weapon details…" />;
  } else if (weapon.status === 'error' && weapon.error.status === 404) {
    content = (
      <StatusMessage tone="error" title="Weapon not available">
        <p>{weapon.error.message}</p>
        <p>It may not be confirmed for the selected game version or platform.</p>
      </StatusMessage>
    );
  } else if (weapon.status === 'error') {
    content = <RequestError error={weapon.error} onRetry={weapon.retry} />;
  } else {
    content = <WeaponDetailContent weapon={weapon.data} scopeDescription={scopeDescription} />;
  }

  return (
    <section aria-label="Weapon details">
      <button type="button" className="button button--ghost back-button" onClick={onBack}>
        ← Back to catalogue
      </button>
      {content}
    </section>
  );
}
