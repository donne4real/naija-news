// Shared by the signup functions. Kept outside functions/ because Pages turns files there into routes.

const HOUR = 3600 * 1000;
const enc = new TextEncoder();

export const missing = (env, names) => names.some((n) => !env[n]);

export function cleanEmail(value) {
  const email = String(value ?? "").trim().toLowerCase();
  return email.length <= 254 && /^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z0-9-]{2,}$/.test(email) ? email : null;
}

export const escapeHtml = (s) =>
  String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const toB64 = (bytes) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const fromB64 = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

// The Resend key doubles as the signing secret: one less setting, and replacing it only voids pending links.
const hmacKey = (env) =>
  crypto.subtle.importKey("raw", enc.encode(`naija-signup:${env.RESEND_API_KEY}`), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);

export async function sign(env, text) {
  return toB64(new Uint8Array(await crypto.subtle.sign("HMAC", await hmacKey(env), enc.encode(text))));
}

/** Signed "this address asked to join" token, valid for about 48 hours. Identical within the same hour. */
export async function makeToken(env, email) {
  const expires = Math.floor(Date.now() / HOUR) * HOUR + 48 * HOUR;
  const payload = toB64(enc.encode(JSON.stringify({ e: email, x: expires })));
  return `${payload}.${await sign(env, payload)}`;
}

/** Return the email address in a valid, unexpired token, else null. */
export async function readToken(env, token) {
  try {
    const [payload, sig] = String(token ?? "").split(".");
    if (!(await crypto.subtle.verify("HMAC", await hmacKey(env), fromB64(sig), enc.encode(payload)))) return null;
    const { e, x } = JSON.parse(new TextDecoder().decode(fromB64(payload)));
    return x > Date.now() ? cleanEmail(e) : null;
  } catch {
    return null;
  }
}

export function resend(env, method, path, body, headers = {}) {
  return fetch(`https://api.resend.com${path}`, {
    method,
    headers: { Authorization: `Bearer ${env.RESEND_API_KEY}`, "Content-Type": "application/json", ...headers },
    body: body && JSON.stringify(body),
  });
}
