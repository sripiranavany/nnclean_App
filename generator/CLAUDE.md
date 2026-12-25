# nnclean Social Post Generator

## Goal
Weekly auto-generated social media post (banner + caption) for **nnclean**, a cleaning service in Switzerland.
Posts go to the business Facebook Page, Instagram, and WhatsApp Status, but only after the owner approves in an Android app.
Everything must use free / open-source tools. No paid LLM or image APIs.

## Decisions already made
- **Architecture (Option B):** GitHub Actions backend + Kotlin Android approval app. No dedicated server. The owner's WordPress hosting is NOT used (it can't run Python/Kotlin services).
- **LLM:** Google Gemini API (free tier) for German caption + headline text only. Check current free-tier limits and model names in the docs before coding.
- **Language:** German (Swiss High German, use "ss" not "ß"). Keep the language configurable (FR/IT possible later).
- **Banner:** NOT AI-drawn. Built from a template with Python Pillow: background photo (Unsplash/Pexels free API or brand gradient) + logo + brand colours + LLM headline. AI image models garble text.
  - Export 1080x1350 (4:5 FB/IG feed, flyer style matching the owner's sample in sample/) and 1080x1920 (WhatsApp Status).
  - Photos: owner's own photos in generator/assets/photos/ first, then Pexels (free, new keys paused Dec 2026), then Pixabay (free; key only works as URL parameter, so never log those URLs), then optional Gemini image background (paid, off by default; text is still Pillow only). Icons: Material Symbols pre-rendered to assets/icons/ by prepare_icons.py.
- **"Business trend" input:** hand-built seasonal calendar + free data, not Google Trends scraping:
  - Seasonal calendar: Frühjahrsputz, Wohnungsabgabe/Endreinigung with Abgabegarantie (Swiss move-out dates end of March/June/Sept), pre-Christmas/New Year, Easter, summer windows, autumn gutters/leaves
  - Holidays: Nager.Date API
  - Weather: Open-Meteo API
  - Optional: pytrends for Swiss search terms (bonus only)
  - Rotate content types: tip, offer, before/after, FAQ, seasonal reminder. Avoid repeating recent topics (keep post history).

## Flow
```
Workflow 1 (cron, weekly)
  -> build context (date, holiday, season, weather)
  -> Gemini writes caption + headline
  -> Pillow builds banners
  -> upload image to public URL (GitHub Pages or Cloudinary free)
  -> save pending post JSON (in repo, or Firestore free tier)
  -> send FCM push to Android app

Android app (Kotlin, Jetpack Compose)
  -> shows preview, [Approve] [Edit] [Regenerate] [Reject]
  -> Approve triggers GitHub API (repository_dispatch / workflow_dispatch)
     using a fine-grained token limited to this repo with Actions permission only

Workflow 2 (on approve)
  -> publish to Facebook Page (Graph API /{page-id}/photos)
  -> publish to Instagram (Graph API: create media container, then publish; needs public image URL)

WhatsApp Status
  -> NO official API. App fires a share Intent with the 1080x1920 image; the owner taps "My status".
```

## Platform notes
- Meta: needs a developer app, Instagram Business/Creator account linked to the FB Page, long-lived Page token. Dev mode is enough for own page (admin). Permission names (pages_manage_posts, instagram_content_publish) change often, so verify in current docs.
- GitHub scheduled workflows can be 10-30 min late and get disabled after 60 days of repo inactivity. Committing each week's post keeps the repo active.
- All secrets (Gemini key, Meta tokens, Firebase service account) go in GitHub Secrets, never in code.
- Alternative approval channel if FCM is a hassle: free Telegram bot with inline buttons.

## Planned repo layout
```
/generator        Python: context.py, gemini.py, banner.py, publish.py, notify.py
/generator/assets logo, fonts, brand colours config
/.github/workflows  generate.yml (cron), publish.yml (on approve)
/android          Kotlin app (Compose, Retrofit/Ktor, FCM)
```

## Build order
1. Context + prompt logic, tested as a local script
2. Banner template generator
3. Facebook + Instagram publishing
4. Android app with preview + Approve
5. FCM push + weekly cron
6. WhatsApp share Intent

## Business details (from https://www.nnclean.ch/)
- Services (CONFIRMED by owner): Reinigungsdienste (cleaning), Umzugsdienstleistungen (moving: packing, transport, unpacking), Demontage & Entsorgung (dismantling, disposal, recycling). Painting is NOT offered, so never write posts about it.
- Location: Hofwilstrasse 138, 3053 Münchenbuchsee (Bern region). Service area: see "Decisions on open questions".
- Tone: formal German, polite "Sie" form, professional and polished (site uses words like Exzellenz, Leidenschaft, stressfreies Leben)
- Contact: info@nnclean.ch, 076 761 79 37
- Social (CONFIRMED by the owner on 2026-12-19; the earlier links found on the website were outdated or cached, so do not use them):
  - Facebook: https://www.facebook.com/nncleanreinigungumzug/
  - Instagram: https://www.instagram.com/nncleanreinigungumzug/
  - TikTok: not needed, ignore it
  - WhatsApp: no link on the site, only a chat widget. Owner's number: 076 761 79 37 (confirm it is the WhatsApp number)
- The Graph API needs the numeric Facebook Page ID and the Instagram Business account ID, NOT these URLs/handles. Look them up with the Graph API Explorer after the Meta app is created.
- Logo: https://www.nnclean.ch/wp-content/uploads/2024/02/logo.png (footer variant: logo-1-2.png in the same folder)
- Brand colours: not in the page text. Extract dominant colours from the logo (Pillow / colorthief), or ask the owner. Style: professional cleaning-service look (clean, trustworthy). Owner will provide the font.

## Decisions on open questions
- Language: German only (formal "Sie"), kept configurable
- Image hosting: GitHub Pages (no extra account). Cloudinary only as a fallback.
- Pending-post storage: JSON files in the repo (e.g. pending/YYYY-MM-DD.json), read via GitHub API. Firestore is a later option.
- Service priority for post rotation: cleaning and disposal = highest, moving = high. Use weighted rotation (e.g. cleaning 40%, disposal 35%, moving 25%), configurable in generator/config.json.
- Fonts and colours: extract colours from the logo (Pillow / colorthief) and pick a professional look. Pick a clean, professional free font (Google Fonts, e.g. Inter, Poppins or Montserrat; check the logo's lettering for the closest match). Store them in one config file (generator/assets/brand.json) so they are easy to change.
- Service area (CONFIRMED 2026-12-21): Zürich, Bern, Basel, Luzern, Lausanne, Lugano, Solothurn, Aarau, Wallisellen, Rüschlikon; posts say "in der ganzen Schweiz". All in generator/config.json `service_area` (cities, cantons for holidays: a holiday counts if nationwide or valid in at least half of the cantons; weather from Bern). Posts stay German only.
- Daily report (Tagesrapport, 2026-12-25): app -> Apps Script web app -> private Google Sheet (`sheets/`), with an access key. Never via GitHub or this repo: the entries are private business data. Reminder is a local alarm in the app.
- GitHub repo is PUBLIC, so GitHub Pages is free. Never commit secrets; tokens only in GitHub Secrets. Pending posts and generated images are public, so only commit content that is meant to be published.

## Security requirements (the repo is PUBLIC, follow these strictly)
1. **No secret in code or git history, ever.** The Android app is in the same public repo, so never hardcode the GitHub token, Gemini key, Meta tokens or Firebase service account. The app asks for the GitHub token at first run and stores it with the Android Keystore / EncryptedSharedPreferences. Add .gitignore for: .env, local.properties, *.jks, *.keystore, service-account*.json, google-services.json. Enable GitHub secret scanning + push protection, and add a gitleaks pre-commit hook.
2. **The approve token must be minimal.** Use a fine-grained PAT limited to this one repo with only "Actions: read and write" and the approve trigger must be `workflow_dispatch`. Do NOT use `repository_dispatch` (it needs Contents: write, which would let a leaked token change code and steal secrets). Set an expiry (e.g. 90 days) and rotate.
3. **Publish only what was approved.** The publish workflow takes ONLY a post ID (no caption or image URL as input), loads the pending JSON from the repo, and checks that status == "approved_pending" and that a SHA-256 hash of caption+image matches the hash shown on the approval screen. Mark as "published" after posting (idempotent, no double posts). Use `concurrency:` to block parallel runs.
   - Implemented as: workflow inputs are `post_id` + `content_sha256` (the hash shown in the app; it can't inject content). Status values: `approved_pending` = staged and waiting for the owner's approval (the app has no Contents permission, so the dispatch itself is the approval), then `partially_published` / `published`.
   - Edit / Regenerate / Reject from the app: `review.yml` (workflow_dispatch, inputs post_id, action, content_sha256 of the version shown, optional edits JSON) runs `generator/review.py`. Edits pass the same validator as Gemini output; the result is a new revision that needs approval again. `publish.yml` and `review.yml` share one concurrency group and check out the tip of `main`.
   - Holiday greetings (Weihnachten, Neujahr, Ostern, 1. August; decided 2026-12-22): `greetings.py`, config `greetings`. Staged by the Monday run 1-7 days ahead (ID `<date>-1`), greeting layout without offer. Approving before 08:00 Swiss time on the day sets status `scheduled` + `approved_sha256`; `publish.yml` cron (greeting days only) runs `publish.py --due`, which re-verifies the hash. After `publish_until` (next day) status `expired`, never posted late.
   - GitHub Pages source is "GitHub Actions": pushes made with GITHUB_TOKEN don't trigger branch Pages builds, so `generate.yml` and `review.yml` call the reusable `pages.yml` (workflow_call is the only other trigger). Weekly cron: Mondays 05:17 UTC. FCM: topic `nnclean-posts`, payload = post ID only, sender service account with only the FCM API Admin role.
4. **Workflow hardening:** top-level `permissions: {}` and grant per job only what is needed (contents: write only for the job that commits). Never use `pull_request_target`. Set "Require approval for all outside collaborators" for workflows. Pin third-party actions to a full commit SHA. Never echo secrets; pass them via `env:` and not in command lines; do not enable debug logging. Only run on `schedule` and `workflow_dispatch`.
5. **Protect the repo:** 2FA on the GitHub account; branch protection on main (anyone who can change workflow code can exfiltrate secrets); no extra collaborators; Dependabot on.
6. **Meta tokens:** keep the Page token and App Secret only in GitHub Secrets. Send access tokens in the request header or POST body, never in URL query strings (these end up in logs). 2FA on the Meta Business account. Dev-mode app with only the owner as admin. Know how to revoke: Facebook settings > Business Integrations.
7. **Gemini key:** server side only (GitHub Secret). Never ship it in the APK. If leaked, someone burns the free quota, so rotate in Google AI Studio.
8. **Firebase:** use a service account with only the Firebase Cloud Messaging sender role, stored as a GitHub Secret. FCM payload must not contain secrets (send only the post ID).
9. **Public exposure:** drafts, rejected posts and pending JSON are readable by anyone in a public repo. Never put customer names, addresses, phone numbers, prices not yet public or private data in generated content or logs. Serve GitHub Pages from a dedicated `gh-pages` branch or `/docs` folder that contains only banner images.
10. **Prompt injection:** weather, holiday, trend and image-API data is untrusted text. Pass it to Gemini as data, validate Gemini output (length limit, no URLs or phone numbers except the configured ones, German only), and always show the exact final text for human approval.
11. **Android app:** `allowBackup=false`, HTTPS only (no cleartext), release builds with R8 minify, no logging of tokens, keep the signing keystore outside the repo, sideload only your own signed APK.
