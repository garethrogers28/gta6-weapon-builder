// Functions for calling the backend's catalogue and build APIs.
//
// The backend decides what is verified. These functions only send requests
// and report failures; they never change or fill in the data they receive.

const DEFAULT_API_BASE_URL = import.meta.env.DEV ? 'http://127.0.0.1:8000' : '';

// Vite replaces import.meta.env.VITE_API_BASE_URL with the value from a .env
// file when the app is built. Trailing slashes are removed so paths join cleanly.
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE_URL).replace(/\/+$/, '');

export class ApiError extends Error {
  constructor(message, { status = null, backendUnavailable = false } = {}) {
    super(message);
    this.name = 'ApiError';
    // The HTTP status code, or null when no response was received.
    this.status = status;
    // True when the backend could not be reached at all.
    this.backendUnavailable = backendUnavailable;
  }
}

async function readErrorDetail(response) {
  try {
    const body = await response.json();
    // FastAPI sends a text "detail" for our own errors, and a list of
    // problems, each with a "msg", when a request is badly formed.
    if (typeof body.detail === 'string') {
      return body.detail;
    }
    if (Array.isArray(body.detail)) {
      return body.detail.map((problem) => problem.msg).join('; ');
    }
  } catch {
    // The error response was not JSON, so fall back to the status code below.
  }
  return `The request failed with status ${response.status}.`;
}

// Sends a request and returns the decoded JSON response, or throws an ApiError.
async function requestJson(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    if (error.name === 'AbortError') {
      throw error;
    }
    throw new ApiError(`Cannot reach the backend at ${API_BASE_URL || window.location.origin}. Check that it is running.`, {
      backendUnavailable: true,
    });
  }

  if (!response.ok) {
    throw new ApiError(await readErrorDetail(response), { status: response.status });
  }
  return response.json();
}

function getJson(path, parameters, signal) {
  const url = new URL(API_BASE_URL + path, window.location.origin);
  for (const [name, value] of Object.entries(parameters)) {
    // Empty filters are left out rather than sent as empty values, which the
    // backend would reject.
    if (value !== '' && value !== null && value !== undefined) {
      url.searchParams.set(name, value);
    }
  }
  return requestJson(url, { signal });
}

function postJson(path, body, signal) {
  return requestJson(API_BASE_URL + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
}

export function getWeapons({ search, categoryId, versionId, platformId }, signal) {
  return getJson(
    '/catalogue/weapons',
    { search, category_id: categoryId, version_id: versionId, platform_id: platformId },
    signal,
  );
}

export function getWeapon(weaponId, { versionId, platformId }, signal) {
  return getJson(
    `/catalogue/weapons/${encodeURIComponent(weaponId)}`,
    { version_id: versionId, platform_id: platformId },
    signal,
  );
}

export function getCategories({ versionId, platformId }, signal) {
  return getJson('/catalogue/categories', { version_id: versionId, platform_id: platformId }, signal);
}

export function getVersions(signal) {
  return getJson('/catalogue/versions', {}, signal);
}

export function getPlatforms(signal) {
  return getJson('/catalogue/platforms', {}, signal);
}

// Filter values are text, because that is what form fields use. The backend
// accepts only numbers, so they are converted here. Empty means "not chosen".
function toOptionalNumber(value) {
  return value === '' || value === null || value === undefined ? null : Number(value);
}

export function evaluateBuild({ weaponId, attachmentIds, versionId, platformId }, signal) {
  return postJson(
    '/builds/evaluate',
    {
      weapon_id: weaponId,
      attachment_ids: attachmentIds,
      version_id: toOptionalNumber(versionId),
      platform_id: toOptionalNumber(platformId),
    },
    signal,
  );
}

export function compareBuilds(buildA, buildB, { versionId, platformId }, signal) {
  return postJson('/builds/compare', {
    build_a: buildA,
    build_b: buildB,
    version_id: toOptionalNumber(versionId),
    platform_id: toOptionalNumber(platformId),
  }, signal);
}
