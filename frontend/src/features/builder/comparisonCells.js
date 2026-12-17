// How one build's cell in a comparison row is presented. Every value here
// comes from the backend: the signed differences are calculated there with
// exact decimals, `winner` is only set when evidence establishes which
// direction is better, and `higher_build` only reports numerical ordering
// for community ratings. This module never decides either itself.

export function describeComparisonCell(row, side) {
  const difference = side === 'A' ? row.difference_a : row.difference_b;
  if (difference === null || difference === undefined) {
    return { tone: 'neutral', difference: null, label: null };
  }
  if (row.winner === 'No difference') {
    return { tone: 'neutral', difference: null, label: 'No difference' };
  }

  const unit = row.community_scale?.unit === 'rounds' ? ' rounds' : '';
  const text = `${difference}${unit}`;
  if (row.winner === side) {
    return { tone: 'better', difference: text, label: 'Better' };
  }
  if (row.winner === 'A' || row.winner === 'B') {
    return { tone: 'worse', difference: text, label: 'Worse' };
  }
  // Community ratings: numerical ordering only, never a claim about which is better.
  if (row.higher_build === side) {
    return { tone: 'higher', difference: text, label: 'Higher' };
  }
  if (row.higher_build === 'A' || row.higher_build === 'B') {
    return { tone: 'lower', difference: text, label: 'Lower' };
  }
  // Comparable numbers, but no established better direction.
  return { tone: 'neutral', difference: text, label: null };
}
