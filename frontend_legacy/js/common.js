/* Shared helpers used by index.html and admin.html */

// The API base URL is detected once: if the page itself is served by FastAPI, "/api/health" answers
// on the same origin and we use relative URLs (works on any port). Otherwise (VS Code Live Server,
// file://) we fall back to the default FastAPI address http://localhost:8000.
let apiBasePromise = null;
function getApiBase() {
  if (!apiBasePromise) {
    apiBasePromise = (async () => {
      if (location.protocol !== "file:") {
        try {
          const r = await fetch("/api/health");
          if (r.ok && (r.headers.get("content-type") || "").includes("json")) return "";
        } catch (err) { /* not served by FastAPI */ }
      }
      return "http://localhost:8000";
    })();
  }
  return apiBasePromise;
}

/** Create a DOM element safely. Text is inserted with textContent, so GitHub data can never inject HTML. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

class ApiError extends Error {
  constructor(status, message, fieldErrors = {}) {
    super(message);
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

/** fetch() wrapper that turns every failure into an ApiError with a readable message. */
async function api(path, options = {}) {
  let response;
  try {
    response = await fetch((await getApiBase()) + path, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    });
  } catch (err) {
    throw new ApiError(0, "Cannot reach the RepoLens server. Is it running on port 8000?");
  }
  let data = null;
  try { data = await response.json(); } catch (err) { /* empty or non-JSON body */ }
  if (!response.ok) {
    throw new ApiError(response.status, (data && data.detail) || `Request failed (${response.status})`, (data && data.errors) || {});
  }
  return data;
}

function showToast(message) {
  const toast = document.getElementById("toast");
  if (!toast) return;
  toast.textContent = message;
  toast.classList.remove("hidden");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.add("hidden"), 3000);
}
