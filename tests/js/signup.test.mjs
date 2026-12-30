import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { onRequestGet as showConfirm, onRequestPost as confirm } from "../../functions/api/confirm.js";
import { onRequestPost as subscribe } from "../../functions/api/subscribe.js";

const env = {
  RESEND_API_KEY: "re_test", RESEND_SEGMENT_ID: "seg-1", RESEND_FROM: "Naija News <digest@mail.example>",
  TURNSTILE_SECRET_KEY: "ts-secret",
};
const SITE = "https://news.example";
const realFetch = globalThis.fetch;
let calls, replies;

beforeEach(() => {
  calls = [];
  replies = {};                                       // "METHOD path" -> [status, body]
  globalThis.fetch = async (url, init = {}) => {
    const u = new URL(url);
    const key = `${init.method ?? "GET"} ${u.pathname}`;
    calls.push({ key, headers: init.headers ?? {}, body: init.body ? JSON.parse(init.body) : null });
    const reply = replies[key] ?? [200, { success: true, id: "x" }];
    if (reply instanceof Error) throw reply;
    return new Response(JSON.stringify(reply[1]), { status: reply[0] });
  };
});
afterEach(() => { globalThis.fetch = realFetch; });

const VERIFY = "POST /turnstile/v0/siteverify";
const SEND = "POST /emails";
const keys = () => calls.map((c) => c.key);

function post(path, fields, headers = {}) {
  return new Request(SITE + path, { method: "POST", headers, body: new URLSearchParams(fields) });
}
const signup = (email, over = {}) =>
  subscribe({ env: { ...env, ...over }, request: post("/api/subscribe", { email, "cf-turnstile-response": "tok" }) });
async function tokenFor(email) {
  await signup(email);
  return new URL(calls.find((c) => c.key === SEND).body.text.match(/https:\S+/)[0]).searchParams.get("t");
}
const press = (t) => confirm({ env, request: post("/api/confirm", { t }) });

test("signing up sends a confirmation email and adds nobody yet", async () => {
  const r = await signup("  Ada@Example.com ");
  assert.equal(r.status, 200);
  assert.deepEqual(keys(), [VERIFY, SEND]);
  assert.equal(calls[0].body.secret, "ts-secret");
  assert.equal(calls[0].body.response, "tok");
  const mail = calls[1].body;
  assert.deepEqual(mail.to, ["ada@example.com"]);
  assert.equal(mail.from, env.RESEND_FROM);
  assert.match(mail.text, /https:\/\/news\.example\/api\/confirm\?t=/);
});

test("a bad address is refused before anything is called", async () => {
  for (const bad of ["", "nope", "a@b", "a b@c.com", "a@b.com,c@d.com", "a@b.com\nBcc: x@y.com", "x".repeat(250) + "@example.com"]) {
    const r = await signup(bad);
    assert.equal(r.status, 400, JSON.stringify(bad));
  }
  assert.deepEqual(calls, []);
});

test("a failed bot check sends no email", async () => {
  replies[VERIFY] = [200, { success: false, "error-codes": ["invalid-input-response"] }];
  assert.equal((await signup("ada@example.com")).status, 403);
  assert.deepEqual(keys(), [VERIFY]);
});

test("an unreachable bot check sends no email", async () => {
  replies[VERIFY] = new Error("down");
  assert.equal((await signup("ada@example.com")).status, 502);
  assert.deepEqual(keys(), [VERIFY]);
});

test("repeated signups reuse one idempotency key and an identical email", async () => {
  await signup("ada@example.com");
  await signup("ada@example.com");
  await signup("bola@example.com");
  const sent = calls.filter((c) => c.key === SEND);
  const key = (c) => c.headers["Idempotency-Key"];
  assert.equal(key(sent[0]), key(sent[1]));
  assert.deepEqual(sent[0].body, sent[1].body);
  assert.notEqual(key(sent[0]), key(sent[2]));
  assert.ok(!key(sent[0]).includes("ada"));
});

test("a Resend failure is reported without details", async () => {
  replies[SEND] = [401, { message: "API key is invalid" }];
  const r = await signup("ada@example.com");
  assert.equal(r.status, 502);
  assert.doesNotMatch(await r.text(), /API key/);
});

test("missing settings turn signup off", async () => {
  for (const name of Object.keys(env)) assert.equal((await signup("ada@example.com", { [name]: "" })).status, 503);
  assert.deepEqual(calls, []);
});

test("opening the link only shows a button, so mail scanners cannot confirm", async () => {
  const t = await tokenFor("ada@example.com");
  calls = [];
  const r = await showConfirm({ env, request: new Request(`${SITE}/api/confirm?t=${t}`) });
  const page = await r.text();
  assert.equal(r.status, 200);
  assert.match(page, /<form method="post"/);
  assert.match(page, /ada@example\.com/);
  assert.equal(r.headers.get("Referrer-Policy"), "no-referrer");
  assert.match(r.headers.get("X-Robots-Tag"), /noindex/);
  assert.deepEqual(calls, []);
});

test("confirming adds a new contact to the segment", async () => {
  const t = await tokenFor("ada+news@example.com");
  calls = [];
  replies["PATCH /contacts/ada%2Bnews%40example.com"] = [404, {}];
  assert.equal((await press(t)).status, 200);
  assert.deepEqual(keys(), ["PATCH /contacts/ada%2Bnews%40example.com", "POST /contacts",
    "POST /contacts/ada%2Bnews%40example.com/segments/seg-1"]);
  assert.deepEqual(calls[1].body, { email: "ada+news@example.com", unsubscribed: false });
});

test("confirming turns an unsubscribed contact back on", async () => {
  const t = await tokenFor("ada@example.com");
  calls = [];
  assert.equal((await press(t)).status, 200);
  assert.deepEqual(keys(), ["PATCH /contacts/ada%40example.com", "POST /contacts/ada%40example.com/segments/seg-1"]);
  assert.deepEqual(calls[0].body, { unsubscribed: false });
});

test("a failure while adding is not shown as success", async () => {
  const t = await tokenFor("ada@example.com");
  replies["POST /contacts/ada%40example.com/segments/seg-1"] = [500, {}];
  const r = await press(t);
  assert.equal(r.status, 502);
  assert.doesNotMatch(await r.text(), /subscribed!/i);
});

test("forged, altered and expired links are refused", async (ctx) => {
  const t = await tokenFor("ada@example.com");
  const [, sig] = t.split(".");
  const forged = `${Buffer.from(JSON.stringify({ e: "eve@example.com", x: 9e12 })).toString("base64url")}.${sig}`;
  calls = [];
  for (const bad of ["", "x", "x.y", "é.é", forged, t.slice(0, -3)]) assert.equal((await press(bad)).status, 400, bad);
  ctx.mock.timers.enable({ apis: ["Date"], now: Date.now() + 50 * 3600 * 1000 });
  assert.equal((await press(t)).status, 400);
  assert.deepEqual(calls, []);
});

test("any refusal to update an unknown contact falls back to creating it", async () => {
  const t = await tokenFor("ada@example.com");
  calls = [];
  replies["PATCH /contacts/ada%40example.com"] = [422, {}];
  assert.equal((await press(t)).status, 200);
  assert.equal(keys()[1], "POST /contacts");
});
