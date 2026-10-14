const TOKEN_KEY = "documind_token";

export function loadToken() {
  return sessionStorage.getItem(TOKEN_KEY) || "";
}

export function saveToken(token) {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

async function parseBody(response) {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return { detail: text };
  }
}

function errorMessage(body, fallback) {
  if (!body) return fallback;
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) {
    return body.detail.map((item) => item.msg || String(item)).join(" ");
  }
  return fallback;
}

export async function api(path, { method = "GET", token, json, file } = {}) {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  let body;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (file) {
    body = new FormData();
    body.append("file", file);
  }
  const response = await fetch(path, { method, headers, body });
  const payload = await parseBody(response);
  if (!response.ok) {
    const error = new Error(errorMessage(payload, `Request failed (${response.status})`));
    error.status = response.status;
    throw error;
  }
  return payload;
}
