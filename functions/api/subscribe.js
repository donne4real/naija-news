// POST /api/subscribe: check the visitor is human, then email a confirmation link. Adds nobody by itself.
import { cleanEmail, makeToken, missing, resend, sign } from "../../signup/lib.js";

const reply = (status, message) => Response.json({ ok: status === 200, message }, { status, headers: { "Cache-Control": "no-store" } });

async function isHuman(env, token, ip) {
  const r = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ secret: env.TURNSTILE_SECRET_KEY, response: token, ...(ip && { remoteip: ip }) }),
  });
  return (await r.json()).success === true;
}

export async function onRequestPost({ request, env }) {
  if (missing(env, ["RESEND_API_KEY", "RESEND_SEGMENT_ID", "RESEND_FROM", "TURNSTILE_SECRET_KEY"])) {
    return reply(503, "Signup is not available right now. Please try again later.");
  }
  let form;
  try {
    form = await request.formData();
  } catch {
    return reply(400, "Please enter a valid email address.");
  }
  const email = cleanEmail(form.get("email"));
  if (!email) return reply(400, "Please enter a valid email address.");

  try {
    if (!(await isHuman(env, String(form.get("cf-turnstile-response") ?? ""), request.headers.get("CF-Connecting-IP")))) {
      return reply(403, "The security check did not pass. Please try again.");
    }
    const token = await makeToken(env, email);
    const link = `${new URL(request.url).origin}/api/confirm?t=${token}`;
    const r = await resend(env, "POST", "/emails", {
      from: env.RESEND_FROM,
      to: [email],
      subject: "Confirm your Naija News Digest subscription",
      text: `Confirm that you want the daily Naija News Digest:\n\n${link}\n\nThe link works for 48 hours. If you did not ask for this, ignore this email and you will not be subscribed.`,
      html: `<div style="font-family:system-ui,Arial,sans-serif;max-width:520px;margin:0 auto;padding:20px;color:#222">
<h1 style="color:#008751;font-size:22px">🇳🇬 Naija News Digest</h1>
<p>Please confirm that you want the daily digest.</p>
<p><a href="${link}" style="display:inline-block;background:#00703f;color:#fff;padding:12px 20px;border-radius:8px;text-decoration:none">Confirm subscription</a></p>
<p style="color:#666;font-size:13px">The link works for 48 hours. If you did not ask for this, ignore this email and you will not be subscribed.</p></div>`,
    }, { "Idempotency-Key": `signup-${await sign(env, `mail:${token}`)}` });   // at most one email per address per hour
    if (!r.ok && r.status !== 409) {
      console.error(`confirmation email failed: HTTP ${r.status}`);
      return reply(502, "We could not send the confirmation email. Please try again later.");
    }
  } catch (e) {
    console.error(`signup failed: ${e.name}`);
    return reply(502, "Something went wrong. Please try again later.");
  }
  return reply(200, "Almost done! Check your inbox (and spam folder) for a confirmation email.");
}
