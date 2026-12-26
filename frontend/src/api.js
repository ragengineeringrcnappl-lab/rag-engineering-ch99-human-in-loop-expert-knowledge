// Thin client for both services. Paths go through the nginx prefixes /api/control and /api/data.
const CONTROL = "/api/control";
const DATA = "/api/data";

async function call(base, path, { method = "GET", token, body } = {}) {
  const headers = { Accept: "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`${base}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  return { ok: response.ok, status: response.status, data };
}

export const control = {
  login: (user_id) => call(CONTROL, "/v1/auth/login", { method: "POST", body: { user_id } }),
  policy: () => call(CONTROL, "/v1/review-policy"),
  cases: (token) => call(CONTROL, "/v1/cases", { token }),
  caseDetail: (token, id) => call(CONTROL, `/v1/cases/${id}`, { token }),
  claim: (token, id) => call(CONTROL, `/v1/cases/${id}/claim`, { method: "POST", token }),
  decide: (token, id, body) => call(CONTROL, `/v1/cases/${id}/decisions`, { method: "POST", token, body }),
  adjudicate: (token, id, body) => call(CONTROL, `/v1/cases/${id}/adjudications`, { method: "POST", token, body }),
  reviewers: (token) => call(CONTROL, "/v1/reviewers", { token }),
  changes: (token) => call(CONTROL, "/v1/changes", { token }),
  approve: (token, id, body) => call(CONTROL, `/v1/changes/${id}/approvals`, { method: "POST", token, body }),
  publish: (token, id) => call(CONTROL, `/v1/changes/${id}/publish`, { method: "POST", token }),
  rollback: (token, id, body) => call(CONTROL, `/v1/changes/${id}/rollback`, { method: "POST", token, body }),
  passages: (token) => call(CONTROL, "/v1/passages", { token }),
  metrics: (token) => call(CONTROL, "/v1/metrics", { token }),
  audit: (token) => call(CONTROL, "/v1/audit/events?limit=100", { token }),
  openapi: () => call(CONTROL, "/openapi.json"),
};

export const data = {
  ask: (token, body) => call(DATA, "/v1/ask", { method: "POST", token, body }),
  passages: () => call(DATA, "/v1/passages"),
  status: () => call(DATA, "/v1/status"),
  openapi: () => call(DATA, "/openapi.json"),
};
