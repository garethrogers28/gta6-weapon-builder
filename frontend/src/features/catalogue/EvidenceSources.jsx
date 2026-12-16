import { isWebAddress } from './webAddress.js';

const SOURCE_TYPE_LABELS = {
  official_rockstar: 'Official Rockstar',
  gameplay_capture: 'Gameplay capture',
  community_source: 'Community source',
};

function describeScope(scope, label, allText, unknownText) {
  if (scope === 'specific') {
    return label;
  }
  if (scope === 'all') {
    return allText;
  }
  return unknownText;
}

function EvidenceSource({ source }) {
  const versionText = describeScope(source.version_scope, source.game_version, 'All versions', 'Version unknown');
  const platformText = describeScope(source.platform_scope, source.platform, 'All platforms', 'Platform unknown');

  return (
    <li className="evidence__item">
      {isWebAddress(source.source_url) ? (
        <a href={source.source_url} target="_blank" rel="noopener noreferrer">
          {source.source_name}
        </a>
      ) : (
        // Not a web address, so it is shown as text rather than a link.
        <span>
          {source.source_name} ({source.source_url})
        </span>
      )}
      <span className="evidence__meta">
        {SOURCE_TYPE_LABELS[source.source_type] || source.source_type} · {versionText} · {platformText} · Verified{' '}
        {source.current_review.date_checked}
      </span>
      {source.game_context && <span className="evidence__note">Context: {source.game_context}</span>}
      {source.notes && <span className="evidence__note">{source.notes}</span>}
      {source.current_review.notes && <span className="evidence__note">Review: {source.current_review.notes}</span>}
    </li>
  );
}

// A collapsible list of the verified sources behind one piece of information.
export default function EvidenceSources({ sources, label = 'Sources' }) {
  if (sources.length === 0) {
    return null;
  }

  return (
    <details className="evidence">
      <summary>
        {label} ({sources.length})
      </summary>
      <ul className="evidence__list">
        {sources.map((source) => (
          <EvidenceSource key={source.evidence_id} source={source} />
        ))}
      </ul>
    </details>
  );
}
