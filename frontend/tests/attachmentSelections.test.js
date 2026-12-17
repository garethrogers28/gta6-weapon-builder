import assert from 'node:assert/strict';
import test from 'node:test';
import { groupAttachments, replaceCategorySelection } from '../src/features/builder/attachmentSelections.js';

const first = { attachment_id: 1, selectable: true, category: { name: 'Fictional Group A' } };
const second = { ...first, attachment_id: 2 };
const other = { attachment_id: 3, selectable: true, category: { name: 'Fictional Group B' } };

test('choosing a new option replaces only the selected category; Default clears only that category', () => {
  const [a, b] = groupAttachments([first, other, second]);
  const initial = replaceCategorySelection([], a.options, first.attachment_id);
  assert.deepEqual(initial, [1]);
  const both = replaceCategorySelection(initial, b.options, other.attachment_id);
  assert.deepEqual(both, [1, 3]);
  const replaced = replaceCategorySelection(both, a.options, second.attachment_id);
  assert.deepEqual(replaced, [3, 2]);
  assert.deepEqual(replaceCategorySelection(replaced, a.options, null), [3]);
  assert.deepEqual(both, [1, 3]);
});

test('uncategorized selectable options do not share an invented slot or affect another build', () => {
  const [a, b] = groupAttachments([
    { attachment_id: 4, selectable: true, category: null, name: 'Fictional one' },
    { attachment_id: 5, selectable: true, category: null, name: 'Fictional two' },
  ]);
  const buildA = [4];
  const buildB = [5];
  assert.deepEqual(replaceCategorySelection(buildA, b.options, 5), [4, 5]);
  assert.deepEqual(replaceCategorySelection(buildB, a.options, null), [5]);
  assert.deepEqual(buildA, [4]);
  assert.deepEqual(buildB, [5]);
});
