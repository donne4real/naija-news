# Owner setup checklist

Three things only the owner can do. Do them in this order: the domain comes first because analytics and the subscribe page both refer to it.

Run every `gh` command from the repo folder (`naija-news`). `gh secret set NAME` asks you to paste the value, so it never lands in your shell history.

---

## 1. Custom domain (~20 min, plus DNS wait)

1. **Pick and buy a domain.** If your DNS is on Cloudflare, the simplest route is Cloudflare dashboard -> Domain Registration -> Register Domains (sold at cost). Any registrar works; you will point its nameservers at Cloudflare, or add a CNAME.
2. **Attach it to the Pages project.** Cloudflare dashboard -> Workers & Pages -> `naija-news` -> Custom domains -> Set up a custom domain -> enter e.g. `naijanewsdigest.com` (and optionally `www.`).
   - Domain on Cloudflare: it adds the DNS record for you.
   - Domain elsewhere: add the CNAME it shows (`<yourdomain>` -> `naija-news.pages.dev`), or move nameservers to Cloudflare.
3. **Wait for "Active"** (certificate issuing; minutes to a few hours). Open `https://<yourdomain>/` to confirm.
4. **Tell the site its new address.**
   ```bash
   gh secret set SITE_URL
   # paste: https://<yourdomain>   (no trailing slash)
   ```
5. **Redeploy** so the RSS feed, sitemap, canonical and OG URLs switch over:
   ```bash
   gh workflow run "Daily Naija News Digest"
   ```
   Today's digest already exists, so this just rebuilds and deploys.
6. **Verify:** `https://<yourdomain>/sitemap.xml` lists your domain, and `https://<yourdomain>/feed.xml` has `atom:link href="https://<yourdomain>/feed.xml"`.
7. *(Optional)* Redirect `naija-news.pages.dev` to the new domain (Cloudflare -> Rules -> Redirect Rules) so old links and feed readers follow.

## 2. Cloudflare Web Analytics (~10 min, after step 1)

1. Cloudflare dashboard -> Analytics & Logs -> Web Analytics -> Add a site.
2. Hostname: your new domain. Choose the **manual snippet** option (JS snippet), not automatic setup.
3. In the snippet, copy only the token: `data-cf-beacon='{"token": "THIS-PART"}'`.
4. Store it and redeploy:
   ```bash
   gh secret set CF_ANALYTICS_TOKEN
   gh workflow run "Daily Naija News Digest"
   ```
5. **Do not also enable the one-click Web Analytics toggle on the Pages project.** The site already injects the beacon once the secret is set; both would double-count.
6. Verify: view-source on the homepage shows `cloudflareinsights.com/beacon.min.js`. Visits show up in the dashboard within a few minutes.

## 3. Email subscribers (decide first, then ~30 min)

The homepage shows a signup form once the two Turnstile keys are set. The digest itself is sent through Resend (free for up to 1,000 contacts).

1. **Bot check for the form:** in Cloudflare, open **Turnstile**, add a widget for your domain (Managed mode), then run `gh secret set TURNSTILE_SITE_KEY` and `gh secret set TURNSTILE_SECRET_KEY`.
2. **Resend:** add and verify a sending domain, create a segment, and add **only your own address** to it. Create an API key with **full access**.
3. Save the settings:
   ```bash
   gh secret set RESEND_API_KEY
   gh secret set RESEND_SEGMENT_ID   # the segment's ID, not the API key
   gh secret set RESEND_FROM         # e.g. Naija News <digest@mail.yourdomain.com>
   ```
4. **Test:** run the workflow with **rerender** unticked. If today's digest has not been emailed yet, it is sent to the segment.
5. When the test looks right, add your subscribers to the segment. New people join through the form.
6. Check the newsletter rules where your readers are (NDPR in Nigeria; CAN-SPAM, which asks for a postal address, or GDPR elsewhere). Resend handles the unsubscribe link.

---

## Final check (5 min)

- [ ] Homepage loads on the custom domain and shows today's digest
- [ ] Share the homepage link in WhatsApp/X: the green OG preview image appears
- [ ] `/feed.xml` and `/sitemap.xml` use the new domain
- [ ] Analytics shows your own visit
- [ ] Signing up with your own address sends a confirmation email
- [ ] Tomorrow morning: the scheduled run succeeded (GitHub -> Actions)
