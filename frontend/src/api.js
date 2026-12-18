/* fetch() wrapper: every failure becomes an ApiError with a readable message.
   All calls are relative (/api/...): in production the Express gateway serves this app and the API
   on the same origin; in development Vite proxies /api to the gateway (see vite.config.js). */
export class ApiError extends Error {
  constructor(status, message, fieldErrors = {}, data = null) {
    super(message);
    this.status = status;
    this.fieldErrors = fieldErrors;
    this.data = data;                    // the whole JSON error body (e.g. { existing_id } on a duplicate import)
  }
}

export async function api(path, options = {}) {
  let response;
  try {
    // A FormData body (file upload) must NOT get a Content-Type: the browser adds it with the multipart boundary.
    const isForm = typeof FormData !== "undefined" && options.body instanceof FormData;
    response = await fetch(path, {
      credentials: "same-origin",            // send the HttpOnly login cookie
      ...options,
      headers: { ...(isForm ? {} : { "Content-Type": "application/json" }), ...(options.headers || {}) },
    });
  } catch (err) {
    throw new ApiError(0, "Cannot reach the RepoLens server. Is the Express gateway running on port 3000?");
  }
  let data = null;
  try { data = await response.json(); } catch (err) { /* empty or non-JSON body */ }
  if (!response.ok) {
    throw new ApiError(response.status, (data && data.detail) || `Request failed (${response.status})`, (data && data.errors) || {}, data);
  }
  return data;
}
