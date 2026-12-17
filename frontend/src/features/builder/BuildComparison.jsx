import { useState } from 'react';
import { compareBuilds, evaluateBuild, getWeapon, getWeapons } from '../../api/catalogueClient.js';
import { useApiData } from '../../api/useApiData.js';
import { CategoryFilter } from '../catalogue/CatalogueFilters.jsx';
import EvidenceSources from '../catalogue/EvidenceSources.jsx';
import RequestError from '../catalogue/RequestError.jsx';
import StatusMessage from '../catalogue/StatusMessage.jsx';
import UnavailableNotice from '../catalogue/UnavailableNotice.jsx';
import WeaponImage from '../catalogue/WeaponImage.jsx';
import AttachmentPicker from './AttachmentPicker.jsx';
import { describeComparisonCell } from './comparisonCells.js';
import { CombinationBanner, EstimateNotice, EvaluatedValue, RatingDetails } from './WeaponBuilder.jsx';

function BuildOptions({ build, scope, onChange }) {
  const weapon = useApiData(
    (signal) => getWeapon(build.weapon_id, scope, signal),
    [build.weapon_id, scope.versionId, scope.platformId],
  );
  if (weapon.status === 'loading') return <StatusMessage title="Loading weapon..." />;
  if (weapon.status === 'error') return <RequestError error={weapon.error} onRetry={weapon.retry} />;

  const { main_image: image, name, attachments } = weapon.data;
  const ids = build.attachment_ids;
  const selected = attachments.filter((item) => ids.includes(item.attachment_id));

  return (
    <>
      <div className="compare-picker__media">
        <WeaponImage image={image.value} unavailableReason={image.reason} altText={name.value || 'Weapon image'} />
        {image.value && (image.value.attribution || image.value.permission_terms) && (
          <details className="rating-details">
            <summary>Image credits and terms</summary>
            {image.value.attribution && <p className="small-print">
              {image.value.attribution} {!image.value.attribution_verified && '(Credit not verified)'}
            </p>}
            {image.value.permission_terms && <p className="small-print">{image.value.permission_terms}</p>}
          </details>
        )}
      </div>
      <details className="compare-attachments">
        <summary>
          Edit attachments <span className="compare-attachments__count">({selected.length})</span>
          {selected.length > 0 && <span className="compare-attachments__selected">
            {selected.map((item) => item.name).join(' · ')}
          </span>}
        </summary>
        <AttachmentPicker
          attachments={attachments}
          selectedIds={ids}
          onChange={(attachmentIds) => onChange({ ...build, attachment_ids: attachmentIds })}
        />
      </details>
    </>
  );
}

function BuildPicker({ side, weapons, build, scope, onChange, summary }) {
  return (
    <section className="panel compare-picker" aria-label={`Build ${side}`}>
      <div className="compare-picker__selection">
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
      </div>
      {build && <BuildOptions key={build.weapon_id} build={build} scope={scope} onChange={onChange} />}
      {summary && (
        <CombinationBanner combination={summary.combination} estimated={Boolean(summary.community_estimate)} compact />
      )}
      {summary && <EstimateNotice estimate={summary.community_estimate} compact />}
    </section>
  );
}

function RatingCell({ side, row, rating, combination }) {
  const cell = describeComparisonCell(row, side);
  const other = side === 'A' ? 'B' : 'A';
  return (
    <div className={`build-ratings__column compare-value compare-value--${side.toLowerCase()} compare-value--${cell.tone}`}>
      <span className="compare-value__build field-label">Build {side}</span>
      {rating ? (
        <div className="compare-value__line">
          <EvaluatedValue rating={rating} combination={combination} showChange={false} />
          {cell.difference && (
            <span className="compare-value__difference">
              <span className="visually-hidden">Difference from Build {other}: </span>({cell.difference})
            </span>
          )}
        </div>
      ) : <UnavailableNotice reason="Stat not recorded" />}
      {/* "No difference" stays visible; directional labels are for screen readers only, because the
          green highlight and the visible signed difference already show them. */}
      {cell.label && (
        <span className={cell.tone === 'neutral' ? 'compare-value__result' : 'visually-hidden'}>{cell.label}</span>
      )}
    </div>
  );
}

function ComparisonRatings({ comparison }) {
  const { comparison_valid, stats } = comparison;
  const highlightsBetter = stats.some((row) => row.winner === 'A' || row.winner === 'B');
  const highlightsHigher = stats.some((row) => row.higher_build);
  const estimated = stats.some((row) => [row.rating_a, row.rating_b]
    .some((rating) => rating?.value_source === 'community_estimate'));
  const reasons = new Map();
  for (const row of stats) {
    if (row.difference !== null || !row.reason || !comparison_valid) continue;
    if (!reasons.has(row.reason)) reasons.set(row.reason, []);
    reasons.get(row.reason).push(row);
  }

  return (
    <section className="panel comparison-ratings" aria-label="Rating comparison">
      {(highlightsBetter || highlightsHigher || estimated) && (
        <p className="comparison-ratings__key">
          {highlightsBetter && 'Green highlights the better verified rating. '}
          {estimated && 'Customised ratings are community estimates and may differ from in-game results. '}
          {highlightsHigher && (estimated ? 'Green highlights the higher community value.' : 'Green highlights the higher community rating.')}
        </p>
      )}
      {[...reasons].map(([reason, rows]) => {
        if (rows.length < 2) return null;
        return (
          <p key={reason} className="comparison-ratings__key">
            {rows.length < stats.length && `${rows.map((row) => row.stat_name).join(', ')}: `}
            {reason}
          </p>
        );
      })}
      {!comparison_valid && <StatusMessage tone="error" title="Cannot compare incompatible builds">
        <p>Change the highlighted combination to continue.</p>
      </StatusMessage>}
      {!stats.length && <StatusMessage title="No stats available" />}
      {stats.length > 0 && (
        <div className="compare-stat compare-stat--head" aria-hidden="true">
          <span>Build A</span><span>Statistic</span><span>Build B</span>
        </div>
      )}
      {stats.map((row) => (
        <section key={row.stat_id} className="compare-stat" aria-labelledby={`compare-stat-${row.stat_id}`}>
          <div className="compare-stat__metric">
            <h3 id={`compare-stat-${row.stat_id}`}>{row.stat_name}</h3>
            {row.difference === null && comparison_valid && reasons.get(row.reason)?.length === 1 &&
              row.rating_a?.available && row.rating_b?.available && (
              <UnavailableNotice field="Difference" reason={row.reason} />
            )}
            {row.difference !== null && row.better_direction && row.winner !== 'No difference' && (
              <span className="small-print compare-stat__direction">
                {row.better_direction === 'higher' ? 'Higher' : 'Lower'} is better
              </span>
            )}
          </div>
          <RatingCell side="A" row={row} rating={row.rating_a} combination={comparison.build_a.combination} />
          <RatingCell side="B" row={row} rating={row.rating_b} combination={comparison.build_b.combination} />
          <details className="rating-details compare-stat__details">
            <summary>Rating details</summary>
            {row.community_scale && (
              <p className="small-print">
                <a href={row.community_scale.source_url} target="_blank" rel="noopener noreferrer">MetaForge scale guide</a>
                {row.community_scale.unit === 'rounds' ? ' · Capacity in rounds' : ' · Rating out of 10'}
              </p>
            )}
            {row.reason && <p className="small-print">{row.reason}</p>}
            <div className="compare-pair">
              {[[row.rating_a, 'A'], [row.rating_b, 'B']].map(([rating, side]) => (
                <div key={side}>
                  <strong className="field-label">Build {side}</strong>
                  {rating ? <RatingDetails rating={rating} /> : <p className="small-print">Stat not recorded</p>}
                </div>
              ))}
            </div>
            {row.scale_evidence && <EvidenceSources sources={[row.scale_evidence]} label="Shared scale source" />}
            {row.direction_evidence && <EvidenceSources sources={[row.direction_evidence]} label="Direction source" />}
          </details>
        </section>
      ))}
    </section>
  );
}

function filterWeapons(weapons, categoryId) {
  return categoryId === '' ? weapons : weapons.filter(
    (weapon) => weapon.category.available && String(weapon.category.value.id) === categoryId,
  );
}

export default function BuildComparison({ initialCategoryId, categories, versionId, platformId, scopeDescription }) {
  const [categoryId, setCategoryId] = useState(initialCategoryId);
  const [a, setA] = useState(null);
  const [b, setB] = useState(null);
  const scope = { versionId, platformId };
  const weapons = useApiData((signal) => getWeapons(scope, signal), [versionId, platformId]);
  const allWeapons = weapons.data ?? [];
  const matchingWeapons = filterWeapons(allWeapons, categoryId);

  function changeCategory(nextCategoryId) {
    const matches = filterWeapons(allWeapons, nextCategoryId);
    setCategoryId(nextCategoryId);
    if (a && !matches.some((weapon) => weapon.id === a.weapon_id)) setA(null);
    if (b && !matches.some((weapon) => weapon.id === b.weapon_id)) setB(null);
  }

  const result = useApiData((signal) => {
    if (a && b) return compareBuilds(a, b, scope, signal);
    const build = a || b;
    return evaluateBuild({ ...scope, weaponId: build.weapon_id, attachmentIds: build.attachment_ids }, signal);
  }, [a, b, versionId, platformId], Boolean(a || b));
  const comparison = a && b ? result.data : null;
  // A single build is evaluated on its own until both builds are chosen.
  const summaryA = a && (comparison?.build_a ?? result.data);
  const summaryB = b && (comparison?.build_b ?? result.data);

  return (
    <article className="weapon-detail comparison">
      <header className="page-intro">
        {scopeDescription && <p className="eyebrow">{scopeDescription}</p>}
        <h2>Compare builds</h2>
        <p>Pick two weapons, or compare different setups on the same weapon.</p>
      </header>
      <div className="filters comparison__filter">
        <CategoryFilter
          id="compare-category-filter"
          value={categoryId}
          onChange={changeCategory}
          categories={categories}
        />
        {categories.status === 'error' && <RequestError error={categories.error} onRetry={categories.retry} />}
      </div>
      {weapons.status === 'loading' && <StatusMessage title="Loading catalogue..." />}
      {weapons.status === 'error' && <RequestError error={weapons.error} onRetry={weapons.retry} />}
      {weapons.status === 'success' && (matchingWeapons.length ? (
        <div className="compare-pair">
          <BuildPicker side="A" weapons={matchingWeapons} build={a} scope={scope} onChange={setA} summary={summaryA} />
          <BuildPicker side="B" weapons={matchingWeapons} build={b} scope={scope} onChange={setB} summary={summaryB} />
        </div>
      ) : <StatusMessage title={categoryId ? 'No weapons match this category' : 'No weapons available for this selection'} />)}
      {result.status === 'loading' && <StatusMessage title={a && b ? 'Comparing builds…' : 'Checking build…'} />}
      {result.status === 'error' && <RequestError error={result.error} onRetry={result.retry} />}
      {comparison && <ComparisonRatings comparison={comparison} />}
    </article>
  );
}
