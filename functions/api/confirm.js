// The link in the confirmation email. Opening it only shows a button, because mail scanners
// open links by themselves; pressing the button (POST) adds the address to the Resend segment.
import { escapeHtml, missing, readToken, resend } from "../../signup/lib.js";

function page(status, title, body) {
  return new Response(`<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title} - Naija News Digest</title>
<style>body{font-family:system-ui,Arial,sans-serif;background:#f5f7fa;color:#222;margin:0}main{max-width:480px;margin:48px auto;background:#fff;border-radius:10px;padding:24px;box-shadow:0 2px 8px rgba(0,0,0,.08);overflow-wrap:anywhere}h1{color:#00703f;font-size:22px}a{color:#00703f}button{background:#00703f;color:#fff;border:0;border-radius:8px;padding:12px 20px;font-size:16px;cursor:pointer}
@media(prefers-color-scheme:dark){body{background:#121212;color:#e6e6e6}main{background:#1e1e1e}h1,a{color:#4caf50}}</style></head>
<body><main><h1>${title}</h1>${body}<p><a href="/">Go to today's digest</a></p></main></body></html>`, {
    status,
    headers: {
      "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
      "X-Robots-Tag": "noindex", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
    },
  });
}

const off = () => page(503, "Signup is not available", "<p>Please try again later.</p>");
const badLink = () => page(400, "This link does not work", "<p>It may have expired. Please sign up again on the homepage.</p>");
const isOff = (env) => missing(env, ["RESEND_API_KEY", "RESEND_SEGMENT_ID"]);

export async function onRequestGet({ request, env }) {
  if (isOff(env)) return off();
  const token = new URL(request.url).searchParams.get("t");
  const email = await readToken(env, token);
  if (!email) return badLink();
  return page(200, "Confirm your subscription", `<p>Send the daily digest to <b>${escapeHtml(email)}</b>?</p>
<form method="post" action="/api/confirm"><input type="hidden" name="t" value="${escapeHtml(token)}"><button>Yes, subscribe me</button></form>`);
}

async function addSubscriber(env, email) {
  const contact = `/contacts/${encodeURIComponent(email)}`;
  let r = await resend(env, "PATCH", contact, { unsubscribed: false });      // also brings back someone who had left
  if (!r.ok) r = await resend(env, "POST", "/contacts", { email, unsubscribed: false });
  if (r.ok) r = await resend(env, "POST", `${contact}/segments/${env.RESEND_SEGMENT_ID}`);
  if (!r.ok) console.error(`adding a subscriber failed: HTTP ${r.status}`);
  return r.ok;
}

export async function onRequestPost({ request, env }) {
  if (isOff(env)) return off();
  let email = null;
  try {
    email = await readToken(env, (await request.formData()).get("t"));
  } catch { /* not a form: treated as a bad link */ }
  if (!email) return badLink();
  let added = false;
  try {
    added = await addSubscriber(env, email);
  } catch (e) {
    console.error(`adding a subscriber failed: ${e.name}`);
  }
  return added
    ? page(200, "You're subscribed!", "<p>The next digest will arrive in the morning. Every email has an unsubscribe link.</p>")
    : page(502, "Something went wrong", "<p>You are not subscribed yet. Please go back and press the button again in a few minutes.</p>");
}
