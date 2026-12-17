import assert from 'node:assert/strict';
import test from 'node:test';
import { isCurrentResult, startRequest } from '../src/api/useApiData.js';

// A fake request whose response the test releases by hand, in any order.
function slowRequest() {
  let respond;
  let fail;
  const loadData = (signal) => {
    loadData.signal = signal;
    return new Promise((resolve, reject) => {
      respond = resolve;
      fail = reject;
    });
  };
  loadData.respond = (data) => respond(data);
  loadData.fail = (error) => fail(error);
  return loadData;
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test('an outdated response arriving after a newer one never replaces it', async () => {
  const shown = [];
  const oldSelection = slowRequest();
  const newSelection = slowRequest();

  const cancelOld = startRequest(oldSelection, (outcome) => shown.push(outcome.data));
  // The user changes a selection: the old request is cancelled and a new one starts.
  cancelOld();
  startRequest(newSelection, (outcome) => shown.push(outcome.data));
  assert.equal(oldSelection.signal.aborted, true);

  newSelection.respond('fictional new build');
  await settle();
  // The old response still arrives late, for example because the server ignored the cancellation.
  oldSelection.respond('fictional old build');
  await settle();

  assert.deepEqual(shown, ['fictional new build']);
});

test('cancelling a request does not report its abort as an error', async () => {
  const shown = [];
  const request = slowRequest();
  const cancel = startRequest(request, (outcome) => shown.push(outcome));
  cancel();
  request.fail(new DOMException('Cancelled', 'AbortError'));
  await settle();
  assert.deepEqual(shown, []);
});

test('a current request reports its result or its error', async () => {
  const shown = [];
  const success = slowRequest();
  startRequest(success, (outcome) => shown.push(outcome));
  success.respond('fictional build');
  const failure = slowRequest();
  const error = new Error('Fictional server error');
  startRequest(failure, (outcome) => shown.push(outcome));
  failure.fail(error);
  await settle();
  assert.deepEqual(shown, [
    { status: 'success', data: 'fictional build', error: null },
    { status: 'error', data: null, error },
  ]);
});

test('a stored result is hidden as soon as either comparison build changes', () => {
  const buildA = { weapon_id: 1, attachment_ids: [10] };
  const buildB = { weapon_id: 2, attachment_ids: [] };
  const stored = { status: 'success', data: 'fictional comparison', dependencies: [buildA, buildB, null, null], retryCount: 0 };

  assert.equal(isCurrentResult(stored, [buildA, buildB, null, null], 0, true), true);
  // Changing Build B's selection must not leave the old comparison on screen, and vice versa.
  const changedB = { ...buildB, attachment_ids: [20] };
  assert.equal(isCurrentResult(stored, [buildA, changedB, null, null], 0, true), false);
  const changedA = { ...buildA, attachment_ids: [] };
  assert.equal(isCurrentResult(stored, [changedA, buildB, null, null], 0, true), false);
  // A changed version or platform scope is also a new selection.
  assert.equal(isCurrentResult(stored, [buildA, buildB, 3, null], 0, true), false);
});

test('a result is hidden after a retry, when disabled, or before anything has loaded', () => {
  const stored = { status: 'success', data: 'fictional build', dependencies: [1, '10,20'], retryCount: 0 };
  assert.equal(isCurrentResult(stored, [1, '10,20'], 1, true), false);
  assert.equal(isCurrentResult(stored, [1, '10,20'], 0, false), false);
  assert.equal(isCurrentResult(null, [1, '10,20'], 0, true), false);
  // Builder reset: an empty selection is different from the stored one.
  assert.equal(isCurrentResult(stored, [1, ''], 0, true), false);
});
