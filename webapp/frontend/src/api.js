// Every request to server.py goes through here. Failures become an Error whose message
// is safe to show, with the HTTP status beside it.

export const SIGNED_OUT = "scm-signed-out";

export async function api(path, method = "GET", body) {
  let response;
  let data;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      headers: { "Content-Type": "application/json", "X-Requested-With": "scm-chat" },
      body: body && JSON.stringify(body),
    });
    data = await response.json();
  } catch {
    throw new Error("Can't reach the server. Is webapp/server.py still running?");
  }
  if (!response.ok) {
    // The session ended, for example because it expired. App shows the sign-in page.
    if (response.status === 401 && path !== "session") window.dispatchEvent(new Event(SIGNED_OUT));
    throw Object.assign(new Error(data.error), { status: response.status });
  }
  return data;
}
