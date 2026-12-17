export function groupAttachments(attachments) {
  const groups = new Map();
  for (const attachment of attachments) {
    const category = attachment.category;
    // Unknown categories cannot be treated as one shared slot.
    const key = category ? `category:${category.name}`
      : attachment.selectable ? `attachment:${attachment.attachment_id}` : 'unavailable';
    if (!groups.has(key)) {
      groups.set(key, {
        key,
        label: category?.name ?? (attachment.selectable ? attachment.name : 'Category unavailable'),
        sourceUrl: category?.source_url,
        options: [],
      });
    }
    groups.get(key).options.push(attachment);
  }
  return [...groups.values()].sort((a, b) => a.label.localeCompare(b.label));
}

export function replaceCategorySelection(selectedIds, options, choiceId) {
  const remaining = selectedIds.filter((id) => !options.some((option) => option.attachment_id === id));
  return choiceId === null ? remaining : [...remaining, choiceId];
}
