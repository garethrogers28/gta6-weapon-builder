import assert from 'node:assert/strict';
import test from 'node:test';
import { describeComparisonCell } from '../src/features/builder/comparisonCells.js';

// Fictional rows shaped like the backend's StatComparison response.
const row = (changes) => ({ difference_a: null, difference_b: null, winner: null, higher_build: null, community_scale: null, ...changes });

test('higher is better: the higher build is better and each shows its own signed difference', () => {
  const higherIsBetter = row({ difference_a: '-0.2', difference_b: '+0.2', winner: 'B', better_direction: 'higher' });
  assert.deepEqual(describeComparisonCell(higherIsBetter, 'A'), { tone: 'worse', difference: '-0.2', label: 'Worse' });
  assert.deepEqual(describeComparisonCell(higherIsBetter, 'B'), { tone: 'better', difference: '+0.2', label: 'Better' });
});

test('lower is better: a positive difference can belong to the worse build', () => {
  const lowerIsBetter = row({ difference_a: '+1', difference_b: '-1', winner: 'B', better_direction: 'lower' });
  assert.deepEqual(describeComparisonCell(lowerIsBetter, 'A'), { tone: 'worse', difference: '+1', label: 'Worse' });
  assert.deepEqual(describeComparisonCell(lowerIsBetter, 'B'), { tone: 'better', difference: '-1', label: 'Better' });
});

test('unknown direction without community ordering shows signed differences neutrally', () => {
  const unknown = row({ difference_a: '-1', difference_b: '+1' });
  assert.deepEqual(describeComparisonCell(unknown, 'A'), { tone: 'neutral', difference: '-1', label: null });
  assert.deepEqual(describeComparisonCell(unknown, 'B'), { tone: 'neutral', difference: '+1', label: null });
});

test('community ratings highlight the higher and lower value, with units', () => {
  const community = row({ difference_a: '-2', difference_b: '+2', higher_build: 'B', community_scale: { unit: 'rounds' } });
  assert.deepEqual(describeComparisonCell(community, 'A'), { tone: 'lower', difference: '-2 rounds', label: 'Lower' });
  assert.deepEqual(describeComparisonCell(community, 'B'), { tone: 'higher', difference: '+2 rounds', label: 'Higher' });
});

test('a verified direction takes precedence over numerical ordering', () => {
  const verified = row({ difference_a: '+1', difference_b: '-1', winner: 'B', better_direction: 'lower', higher_build: 'A' });
  assert.deepEqual(describeComparisonCell(verified, 'A'), { tone: 'worse', difference: '+1', label: 'Worse' });
  assert.deepEqual(describeComparisonCell(verified, 'B'), { tone: 'better', difference: '-1', label: 'Better' });
});

test('equal ratings are neutral and say so; unavailable comparisons show nothing invented', () => {
  const equal = row({ difference_a: '0', difference_b: '0', winner: 'No difference' });
  assert.deepEqual(describeComparisonCell(equal, 'A'), { tone: 'neutral', difference: null, label: 'No difference' });
  const unavailable = row({ reason: 'Build B: Data unavailable' });
  for (const side of ['A', 'B']) {
    assert.deepEqual(describeComparisonCell(unavailable, side), { tone: 'neutral', difference: null, label: null });
  }
});
