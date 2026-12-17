import { useId } from 'react';
import { COMPATIBILITY_LABELS } from '../catalogue/compatibilityLabels.js';
import EvidenceSources from '../catalogue/EvidenceSources.jsx';
import { groupAttachments, replaceCategorySelection } from './attachmentSelections.js';

function AttachmentGroup({ group, selectedIds, onChange }) {
  const radioName = useId();
  const { label, sourceUrl, options } = group;
  const selected = options.find((option) => selectedIds.includes(option.attachment_id));
  const hasDefault = Boolean(sourceUrl) || options.some((option) => option.selectable);
  const hasNotes = options.some((option) => option.provider_note);
  const missingNotes = Boolean(sourceUrl) && options.some((option) => !option.provider_note);

  function choose(id) {
    onChange(replaceCategorySelection(selectedIds, options, id));
  }

  return (
    <details className="attachment-category">
      <summary>
        <strong>{label}</strong>{' '}
        <span className="attachment-category__selection">{selected?.name ?? (hasDefault ? 'Default' : 'Unavailable')}</span>
      </summary>
      <fieldset className="attachment-category__choices" aria-label={label}>
        <ul className="attachments">
          {hasDefault && (
            <li className="attachments__item builder-option">
              <label className="builder-option__label">
                <input type="radio" name={radioName} checked={!selected} onChange={() => choose(null)} />
                <span>Default</span>
              </label>
            </li>
          )}
          {options.map((attachment) => (
            <li key={attachment.attachment_id} className="attachments__item builder-option">
              <label className="builder-option__label">
                <input
                  type="radio"
                  name={radioName}
                  checked={selected?.attachment_id === attachment.attachment_id}
                  disabled={!attachment.selectable}
                  onChange={() => choose(attachment.attachment_id)}
                />
                <span className="attachments__name">{attachment.name}</span>
              </label>
              {attachment.provider_note && (
                // Shown exactly as MetaForge wrote it; it never changes the ratings.
                <span className="attachments__note">Note: {attachment.provider_note.text}</span>
              )}
              {attachment.selection_reason && <span className="attachments__reason">{attachment.selection_reason}</span>}
              {!['confirmed', 'community'].includes(attachment.compatibility) && (
                <span className="attachments__reason">
                  {COMPATIBILITY_LABELS[attachment.compatibility]}
                  {attachment.reason && `: ${attachment.reason}`}
                </span>
              )}
              <EvidenceSources sources={attachment.compatibility_evidence} label="Sources" />
            </li>
          ))}
        </ul>
      </fieldset>
      {missingNotes && (
        <p className="attachment-category__hint">
          {hasNotes ? 'Options without a note have' : 'These options have'} no MetaForge effect information.
        </p>
      )}
      {sourceUrl && (
        <details className="evidence">
          <summary>Category source</summary>
          <a href={sourceUrl}>MetaForge</a> (community classification{hasNotes && ' and effect notes'})
        </details>
      )}
    </details>
  );
}

export default function AttachmentPicker({ attachments, selectedIds, onChange }) {
  if (attachments.length === 0) {
    return <p className="muted">No attachments are recorded for this weapon.</p>;
  }

  return (
    <>
      <div className="attachment-categories">
        {groupAttachments(attachments).map((group) => (
          <AttachmentGroup key={group.key} group={group} selectedIds={selectedIds} onChange={onChange} />
        ))}
      </div>
      <button
        type="button"
        className="button button--ghost builder__reset"
        onClick={() => onChange([])}
        disabled={selectedIds.length === 0}
      >
        Reset selections
      </button>
    </>
  );
}
