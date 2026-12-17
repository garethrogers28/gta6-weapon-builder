import { useState } from 'react';
import { evaluateBuild, getWeapon } from '../../api/catalogueClient.js';
import { useApiData } from '../../api/useApiData.js';
import { COMPATIBILITY_LABELS } from '../catalogue/compatibilityLabels.js';
import EvidenceSources from '../catalogue/EvidenceSources.jsx';
import RatingValue from '../catalogue/RatingValue.jsx';
import RequestError from '../catalogue/RequestError.jsx';
import StatusMessage from '../catalogue/StatusMessage.jsx';
import UnavailableNotice from '../catalogue/UnavailableNotice.jsx';
import VerificationBadge from '../catalogue/VerificationBadge.jsx';
import WeaponImage, { ImageCredit } from '../catalogue/WeaponImage.jsx';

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

export function AttachmentPicker({ attachments, selectedIds, onToggle, onReset }) {
  if (attachments.length === 0) {
    return <p className="muted">No attachments are recorded for this weapon.</p>;
  }

  return (
    <>
      <ul className="attachments">
        {attachments.map((attachment) => (
          <li key={attachment.attachment_id} className="attachments__item builder-option">
            <label className="builder-option__label">
              <input
                type="checkbox"
                checked={selectedIds.includes(attachment.attachment_id)}
                disabled={!attachment.selectable}
                onChange={() => onToggle(attachment.attachment_id)}
              />
              <span className="attachments__name">{attachment.name}</span>
            </label>
            {!attachment.selectable && (
              <span className="attachments__reason">
                {COMPATIBILITY_LABELS[attachment.compatibility] || attachment.compatibility}
                {attachment.reason && `: ${attachment.reason}`}
              </span>
            )}
            <EvidenceSources sources={attachment.compatibility_evidence} label="Sources" />
          </li>
        ))}
      </ul>
      <button
        type="button"
        className="button button--ghost builder__reset"
        onClick={onReset}
        disabled={selectedIds.length === 0}
      >
        Reset selections
      </button>
    </>
  );
}

export function CombinationBanner({ combination, compact = false }) {
  const display = COMBINATION_DISPLAY[combination.status];
  return (
    <div className={`combination combination--${display.tone}${compact ? ' combination--compact' : ''}`}
      role={display.tone === 'error' ? 'alert' : 'status'}>
      <p className="combination__label">{display.label ?? combination.label}</p>
      {!compact && display.explanation && <p className="combination__explanation">{display.explanation}</p>}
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

export function EvaluatedValue({ rating, combination }) {
  const valueSource = describeValueSource(rating);
  const reasonInBanner = ['single_attachment_community', 'combination_not_verified', 'combination_not_possible']
    .includes(combination.status);
  return (
    <>
      {rating.available ? <RatingValue value={rating.value} showScale={false} /> : <UnavailableNotice reason={!reasonInBanner && rating.reason} />}
      {valueSource && <span className="build-ratings__source">{valueSource}</span>}
      {rating.displayed_change && <DisplayedChange change={rating.displayed_change} />}
    </>
  );
}

export function RatingDetails({ rating, includeBase = Boolean(rating.effect_kind) }) {
  const change = rating.displayed_change;
  return (
    <>
      <VerificationBadge verification={rating.verification} />
      {rating.value?.presentation === 'value' && rating.value.numbers_and_scales_agree && (
        <p className="small-print">{rating.value.scale_verified ? `Rating scale: ${rating.value.scale_description}` : 'Scale not verified'}</p>
      )}
      {rating.reason && <p className="small-print">{rating.reason}</p>}
      {change && !change.scale_verified && <p className="small-print">Change scale not verified</p>}
      {change && !change.method_verified && <p className="small-print">Calculation method not established</p>}
      {change?.scale_verified && <p className="small-print">Change scale: {change.scale_description}</p>}
      {change?.method_verified && <p className="small-print">Method: add the verified change to the base rating.</p>}
      {change && <EvidenceSources sources={change.method_evidence} label="Calculation method sources" />}
      <EvidenceSources sources={rating.evidence} label={rating.effect_kind ? 'Effect sources' : 'Rating sources'} />
      {includeBase && rating.base_rating.value?.scale_verified && (
        <p className="small-print">Base scale: {rating.base_rating.value.scale_description}</p>
      )}
      {includeBase && <EvidenceSources sources={rating.base_rating.evidence} label="Base sources" />}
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
      <CombinationBanner combination={build.combination} />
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

  function toggleAttachment(attachmentId) {
    setSelectedIds((current) =>
      current.includes(attachmentId) ? current.filter((id) => id !== attachmentId) : [...current, attachmentId],
    );
  }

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
            onToggle={toggleAttachment}
            onReset={() => setSelectedIds([])}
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
