import { useState } from 'react';
import { evaluateBuild, getWeapon } from '../../api/catalogueClient.js';
import { useApiData } from '../../api/useApiData.js';
import EvidenceSources from '../catalogue/EvidenceSources.jsx';
import RatingValue from '../catalogue/RatingValue.jsx';
import RequestError from '../catalogue/RequestError.jsx';
import StatusMessage from '../catalogue/StatusMessage.jsx';
import UnavailableNotice from '../catalogue/UnavailableNotice.jsx';
import VerificationBadge from '../catalogue/VerificationBadge.jsx';
import WeaponImage, { ImageCredit } from '../catalogue/WeaponImage.jsx';
import AttachmentPicker from './AttachmentPicker.jsx';

// How each combination status from the API is styled, and what it means for
// the user. The backend decides the status; this only presents it.
const COMBINATION_DISPLAY = {
  no_attachments: { tone: 'neutral' },
  single_attachment: { tone: 'confirmed' },
  single_attachment_community: {
    tone: 'community',
    label: 'Attachment effects unavailable',
  },
  combination_verified: { tone: 'confirmed' },
  combination_not_verified: {
    tone: 'warning',
    explanation: 'Ratings are unavailable for this combination.',
  },
  combination_not_possible: {
    tone: 'error',
    explanation: 'Remove an attachment to continue.',
  },
};

function describeValueSource(rating) {
  if (rating.value_source === 'calculated') {
    return 'Calculated from a verified change';
  }
  if (rating.value_source === 'recorded_final_rating') {
    return 'Recorded with these attachments';
  }
  if (rating.effect_kind === 'unchanged') {
    return 'Verified as unchanged';
  }
  return null;
}

export function CombinationBanner({ combination, estimated = false, compact = false }) {
  const display = COMBINATION_DISPLAY[combination.status];
  // When the backend has attempted a community estimate, the "ratings unavailable"
  // wording no longer applies; the estimate notice explains the result instead.
  const label = estimated ? combination.label : (display.label ?? combination.label);
  const explanation = estimated ? null : display.explanation;
  return (
    <div className={`combination combination--${display.tone}${compact ? ' combination--compact' : ''}`}
      role={display.tone === 'error' ? 'alert' : 'status'}>
      <p className="combination__label">{label}</p>
      {!compact && explanation && <p className="combination__explanation">{explanation}</p>}
      {combination.reason && combination.status !== 'single_attachment_community' && (
        <p className="combination__reason">{combination.reason}</p>
      )}
      <EvidenceSources sources={combination.evidence} label="Combination sources" />
    </div>
  );
}

function DisplayedChange({ change }) {
  return (
    <div className="displayed-change">
      <span className="displayed-change__value">
        Verified displayed change <strong>{change.display_text}</strong>
      </span>
      {!change.details_agree && <span className="tag tag--warning">Sources record different details</span>}
    </div>
  );
}

export function EvaluatedValue({ rating, combination, showChange = true }) {
  const valueSource = describeValueSource(rating);
  const reasonInBanner = ['single_attachment_community', 'combination_not_verified', 'combination_not_possible']
    .includes(combination.status);
  // An unchanged estimate ("0") shows just the rating, without a "(0)".
  const change = showChange && rating.change_from_base !== '0' ? rating.change_from_base : null;
  return (
    <>
      {rating.available ? <RatingValue value={rating.value} showScale={false} /> : <UnavailableNotice reason={!reasonInBanner && rating.reason} />}
      {change && (
        <span className={`build-change${change.startsWith('+') ? ' build-change--higher' : ''}`}>
          <span className="visually-hidden">Change from base: </span>({change})
        </span>
      )}
      {valueSource && <span className="build-ratings__source">{valueSource}</span>}
      {rating.displayed_change && <DisplayedChange change={rating.displayed_change} />}
    </>
  );
}

function CommunityChanges({ rating }) {
  return (
    <div className="estimate-details">
      <p className="small-print">
        Community estimate: MetaForge base rating plus the selected modifications' changes, added together.
        Modifications whose notes do not mention this stat are treated as leaving it unchanged.
      </p>
      {rating.community_changes.length > 0 && (
        <ul className="estimate-details__list">
          {rating.community_changes.map((item) => (
            <li key={item.attachment_id} className="small-print">
              {item.attachment_name}: <strong>{item.change}</strong>{' '}
              <span className="muted">(MetaForge note: “{item.note.text}”)</span>{' '}
              <a href={item.note.source_url} target="_blank" rel="noopener noreferrer">Source</a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function RatingDetails({ rating, includeBase = Boolean(rating.effect_kind) }) {
  const change = rating.displayed_change;
  const estimated = rating.value_source === 'community_estimate';
  return (
    <>
      <VerificationBadge verification={rating.verification} />
      {rating.value?.presentation === 'value' && rating.value.numbers_and_scales_agree && (
        <p className="small-print">{rating.value.scale_verified ? `Rating scale: ${rating.value.scale_description}` : 'Scale not verified'}</p>
      )}
      {rating.reason && <p className="small-print">{rating.reason}</p>}
      {rating.community_scale && <CommunityChanges rating={rating} />}
      {change && !change.scale_verified && <p className="small-print">Change scale not verified</p>}
      {change && !change.method_verified && <p className="small-print">Calculation method not established</p>}
      {change?.scale_verified && <p className="small-print">Change scale: {change.scale_description}</p>}
      {change?.method_verified && <p className="small-print">Method: add the verified change to the base rating.</p>}
      {change && <EvidenceSources sources={change.method_evidence} label="Calculation method sources" />}
      {estimated ? (
        // An estimate's evidence is the base rating's evidence, so it is listed once.
        <EvidenceSources sources={rating.evidence} label="Base sources" />
      ) : (
        <EvidenceSources sources={rating.evidence} label={rating.effect_kind ? 'Effect sources' : 'Rating sources'} />
      )}
      {includeBase && !estimated && rating.base_rating.value?.scale_verified && (
        <p className="small-print">Base scale: {rating.base_rating.value.scale_description}</p>
      )}
      {includeBase && !estimated && <EvidenceSources sources={rating.base_rating.evidence} label="Base sources" />}
    </>
  );
}

function EvaluatedRatings({ ratings, hasAttachments, combination }) {
  if (ratings.length === 0) {
    return <p className="muted">No stats are recorded for this weapon.</p>;
  }

  return (
    <ul className="build-ratings">
      {ratings.map((rating) => (
        <li key={rating.stat_id} className="build-ratings__item">
          <span className="ratings__name">{rating.stat_name}</span>
          <div className="build-ratings__column">
            <span className="field-label">Base</span>
            {rating.base_rating.available ? (
              <RatingValue value={rating.base_rating.value} showScale={false} />
            ) : (
              <UnavailableNotice reason={rating.base_rating.reason} />
            )}
          </div>
          {hasAttachments && (
            <div className="build-ratings__column">
              <span className="field-label">With attachments</span>
              <EvaluatedValue rating={rating} combination={combination} />
            </div>
          )}
          <details className="rating-details">
            <summary>Rating details</summary>
            <RatingDetails rating={rating} includeBase={hasAttachments} />
          </details>
        </li>
      ))}
    </ul>
  );
}

export function EstimateNotice({ estimate, compact = false }) {
  if (!estimate) return null;
  if (!estimate.complete) {
    return <p className="estimate-notice estimate-notice--incomplete">{estimate.reason}</p>;
  }
  if (compact) return null;
  return (
    <p className="estimate-notice">Customised ratings are community estimates and may differ from in-game results.</p>
  );
}

function BuildResult({ evaluation }) {
  if (evaluation.status === 'loading') {
    return <StatusMessage title="Evaluating build…" />;
  }
  if (evaluation.status === 'error') {
    return <RequestError error={evaluation.error} onRetry={evaluation.retry} />;
  }

  const build = evaluation.data;
  return (
    <>
      <CombinationBanner combination={build.combination} estimated={Boolean(build.community_estimate)} />
      <EstimateNotice estimate={build.community_estimate} />
      <EvaluatedRatings ratings={build.ratings} hasAttachments={build.selected_attachments.length > 0} combination={build.combination} />
    </>
  );
}

function BuildWorkspace({ weapon, versionId, platformId, scopeDescription }) {
  // The selected attachment ids, in the order they were chosen. They are kept
  // only in memory, so they are cleared when the builder is closed.
  const [selectedIds, setSelectedIds] = useState([]);

  // useApiData cancels the previous evaluation whenever the selection changes,
  // so a slow response for an old selection never replaces a newer one.
  const selectionKey = selectedIds.join(',');
  const evaluation = useApiData(
    (signal) => evaluateBuild({ weaponId: weapon.id, attachmentIds: selectedIds, versionId, platformId }, signal),
    [weapon.id, selectionKey, versionId, platformId],
  );

  const { name, main_image: image } = weapon;
  return (
    <article className="weapon-detail">
      <header className="weapon-detail__header">
        {scopeDescription && <p className="eyebrow">{scopeDescription}</p>}
        <h2 className="weapon-detail__name">
          {name.available ? name.value : <UnavailableNotice field="Name" reason={name.reason} />}
        </h2>
      </header>

      <div className="builder__layout">
        <section className="panel" aria-labelledby="builder-attachments-heading">
          <figure className="weapon-detail__figure builder__image">
            <WeaponImage image={image.value} unavailableReason={image.reason} altText={name.value || 'Weapon image'} />
            {image.value && <ImageCredit image={image.value} />}
          </figure>
          <h3 id="builder-attachments-heading">Attachments</h3>
          <AttachmentPicker
            attachments={weapon.attachments}
            selectedIds={selectedIds}
            onChange={setSelectedIds}
          />
        </section>

        <section className="panel" aria-labelledby="builder-stats-heading">
          <h3 id="builder-stats-heading">Build ratings</h3>
          <BuildResult evaluation={evaluation} />
        </section>
      </div>
    </article>
  );
}

export default function WeaponBuilder({ weaponId, versionId, platformId, scopeDescription, onBack }) {
  // The weapon details supply the name and the list of attachments to choose from.
  const weapon = useApiData(
    (signal) => getWeapon(weaponId, { versionId, platformId }, signal),
    [weaponId, versionId, platformId],
  );

  let content;
  if (weapon.status === 'loading') {
    content = <StatusMessage title="Loading weapon…" />;
  } else if (weapon.status === 'error') {
    content = <RequestError error={weapon.error} onRetry={weapon.retry} />;
  } else {
    content = (
      <BuildWorkspace
        weapon={weapon.data}
        versionId={versionId}
        platformId={platformId}
        scopeDescription={scopeDescription}
      />
    );
  }

  return (
    <section aria-label="Weapon builder">
      <button type="button" className="button button--ghost back-button" onClick={onBack}>
        ← Back to weapon details
      </button>
      {content}
    </section>
  );
}
