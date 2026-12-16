import { useState } from 'react';
import { compareBuilds, getWeapon, getWeapons } from '../../api/catalogueClient.js';
import { useApiData } from '../../api/useApiData.js';
import EvidenceSources from '../catalogue/EvidenceSources.jsx';
import RequestError from '../catalogue/RequestError.jsx';
import StatusMessage from '../catalogue/StatusMessage.jsx';
import UnavailableNotice from '../catalogue/UnavailableNotice.jsx';
import WeaponImage from '../catalogue/WeaponImage.jsx';
import { AttachmentPicker, CombinationBanner, EvaluatedValue } from './WeaponBuilder.jsx';

function BuildOptions({ build, scope, onChange }) {
  const weapon = useApiData(
    (signal) => getWeapon(build.weapon_id, scope, signal),
    [build.weapon_id, scope.versionId, scope.platformId],
  );
  if (weapon.status === 'loading') return <StatusMessage title="Loading weapon..." />;
  if (weapon.status === 'error') return <RequestError error={weapon.error} onRetry={weapon.retry} />;

  const { main_image: image, name, attachments } = weapon.data;
  const ids = build.attachment_ids;
  function toggle(id) {
    const next = ids.includes(id) ? ids.filter((item) => item !== id) : [...ids, id];
    onChange({ ...build, attachment_ids: next });
  }

  return (
    <>
      <WeaponImage image={image.value} unavailableReason={image.reason} altText={name.value || 'Weapon image'} />
      {image.value?.attribution && <p className="image-credit">
        {image.value.attribution} {!image.value.attribution_verified && '(Credit not verified)'}
      </p>}
      {image.value?.permission_terms && <p className="small-print">{image.value.permission_terms}</p>}
      <AttachmentPicker
        attachments={attachments}
        selectedIds={ids}
        onToggle={toggle}
        onReset={() => onChange({ ...build, attachment_ids: [] })}
      />
    </>
  );
}

function BuildPicker({ side, weapons, build, scope, onChange }) {
  return (
    <section className="panel compare-picker" aria-label={`Build ${side}`}>
      <label className="field-label" htmlFor={`weapon-${side}`}>Build {side}</label>
      <select
        id={`weapon-${side}`}
        value={build?.weapon_id ?? ''}
        onChange={(event) => onChange(event.target.value
          ? { weapon_id: Number(event.target.value), attachment_ids: [] }
          : null)}
      >
        <option value="">Choose a weapon</option>
        {weapons.map((weapon) => (
          <option key={weapon.id} value={weapon.id}>
            {weapon.name.available ? weapon.name.value : `Name: Data unavailable (#${weapon.id})`}
          </option>
        ))}
      </select>
      {build && <BuildOptions key={build.weapon_id} build={build} scope={scope} onChange={onChange} />}
    </section>
  );
}

function RatingCell({ side, rating, winner }) {
  const won = winner === side;
  return (
    <div className={`build-ratings__column compare-value${won ? ' compare-value--winner' : ''}`}>
      <strong>Build {side}{won && ' · Better rating'}</strong>
      {rating ? <EvaluatedValue rating={rating} /> : <UnavailableNotice reason="Stat not recorded" />}
      {rating?.effect_kind && <EvidenceSources sources={rating.base_rating.evidence} label="Base sources" />}
    </div>
  );
}

function ComparisonResults({ a, b, scope }) {
  const result = useApiData(
    (signal) => compareBuilds(a, b, scope, signal),
    [a, b, scope.versionId, scope.platformId],
  );
  if (result.status === 'loading') return <StatusMessage title="Comparing builds..." />;
  if (result.status === 'error') return <RequestError error={result.error} onRetry={result.retry} />;
  const { build_a, build_b, comparison_valid, stats } = result.data;
  return (
    <>
      <div className="compare-pair">
        {[build_a, build_b].map((build, index) => (
          <section key={index}>
            <h3>Build {index === 0 ? 'A' : 'B'}</h3>
            <p>{build.selected_attachments.map((item) => item.name).join(', ') || 'No attachments'}</p>
            <CombinationBanner combination={build.combination} />
          </section>
        ))}
      </div>
      {!comparison_valid && <StatusMessage tone="error" title="Cannot compare incompatible builds">
        <p>Change the highlighted combination to continue.</p>
      </StatusMessage>}
      {!stats.length && <StatusMessage title="No verified stats available" />}
      {stats.map((row) => (
        <section key={row.stat_id} className="panel">
          <h3>{row.stat_name}</h3>
          <div className="compare-pair">
            <RatingCell side="A" rating={row.rating_a} winner={row.winner} />
            <RatingCell side="B" rating={row.rating_b} winner={row.winner} />
          </div>
          {row.difference === null ? <UnavailableNotice field="Difference" reason={row.reason} /> : (
            <>
              <strong className="compare-difference">Calculated difference (A − B): {row.difference}</strong>
              {row.winner === 'No difference' && <span> · No difference</span>}
              {row.better_direction && <span> · {row.better_direction === 'higher' ? 'Higher' : 'Lower'} is better</span>}
              {row.reason && <p className="small-print">{row.reason}</p>}
            </>
          )}
          {row.scale_evidence && <EvidenceSources sources={[row.scale_evidence]} label="Scale source" />}
          {row.direction_evidence && <EvidenceSources sources={[row.direction_evidence]} label="Direction source" />}
        </section>
      ))}
    </>
  );
}

export default function BuildComparison({ versionId, platformId, scopeDescription, onBack }) {
  const [a, setA] = useState(null);
  const [b, setB] = useState(null);
  const scope = { versionId, platformId };
  const weapons = useApiData((signal) => getWeapons(scope, signal), [versionId, platformId]);

  return (
    <article className="weapon-detail comparison">
      <button type="button" className="button button--ghost" onClick={onBack}>Back to catalogue</button>
      <header>
        <p className="eyebrow">{scopeDescription}</p>
        <h2>Compare builds</h2>
        <p className="muted">Choose two weapons or try different selections on the same weapon.</p>
      </header>
      {weapons.status === 'loading' && <StatusMessage title="Loading catalogue..." />}
      {weapons.status === 'error' && <RequestError error={weapons.error} onRetry={weapons.retry} />}
      {weapons.status === 'success' && (weapons.data.length ? (
        <div className="compare-pair">
          <BuildPicker side="A" weapons={weapons.data} build={a} scope={scope} onChange={setA} />
          <BuildPicker side="B" weapons={weapons.data} build={b} scope={scope} onChange={setB} />
        </div>
      ) : <StatusMessage title="No verified weapons available for this selection" />)}
      {a && b && (
        <ComparisonResults key={JSON.stringify([a, b])} a={a} b={b} scope={scope} />
      )}
    </article>
  );
}
