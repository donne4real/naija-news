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

The site shows a "Subscribe to the daily email" link only when `BEEHIIV_SUBSCRIBE_URL` is set. The pipeline can also *send* the digest, but check which route fits your plan before you pay for anything.

**Decide the route:**
- **A. Beehiiv sends automatically.** The code creates a Beehiiv post each day using `BEEHIIV_API_KEY` and `BEEHIIV_PUBLICATION_ID`. Check in Beehiiv (Settings -> Integrations -> API) that your plan allows creating posts through the API. If it does not, route A will fail with an API error. Verify this before relying on it.
- **B. Email service sends from the RSS feed.** Create the audience in any email service that offers an RSS-to-email campaign, point it at `https://<yourdomain>/feed.xml`, and skip `BEEHIIV_API_KEY`. The feed has one item per day with the top headlines and links.
- **C. Collect subscribers now, decide sending later.** Set only `BEEHIIV_SUBSCRIBE_URL`. The link appears and you build the list.

**Steps (any route):**
1. Create the publication/audience and enable its public subscribe page. Copy that page URL.
2. Add the link:
   ```bash
   gh secret set BEEHIIV_SUBSCRIBE_URL
   ```
3. Route A only:
   ```bash
   gh secret set BEEHIIV_API_KEY
   gh secret set BEEHIIV_PUBLICATION_ID
   ```
   Do a test first: temporarily keep the post status as draft in the Beehiiv dashboard, or send to yourself only, because the code publishes with status `confirmed` (it sends to everyone).
4. Redeploy and check that the homepage shows the subscribe link:
   ```bash
   gh workflow run "Daily Naija News Digest"
   ```
5. Add an unsubscribe and privacy line for your region (NDPR in Nigeria; CAN-SPAM/GDPR if you have readers elsewhere). A real email service handles the unsubscribe link for you.

---

## Final check (5 min)

- [ ] Homepage loads on the custom domain and shows today's digest
- [ ] Share the homepage link in WhatsApp/X: the green OG preview image appears
- [ ] `/feed.xml` and `/sitemap.xml` use the new domain
- [ ] Analytics shows your own visit
- [ ] Subscribe link opens your signup page
- [ ] Tomorrow morning: the scheduled run succeeded (GitHub -> Actions)
