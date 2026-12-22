# nnclean post generator (build steps 1–5)

Builds the weekly post context, asks Gemini for German banner text + caption, validates it
and renders flyer-style banners with Pillow: 1080x1350 (feed, 4:5) and 1080x1920 (story).

```
pip install -r requirements.txt
python generate.py --offline                       # no network: fallback text
python generate.py --background photo.jpg          # try a specific photo
GEMINI_API_KEY=... PIXABAY_API_KEY=... python generate.py
python context.py --date 2027-03-20                # just print the context
python -m unittest discover -s tests
```

Output goes to `out/<date>/` (git-ignored): `feed.jpg`, `story.jpg`, `background.jpg`, `post.json`
(final caption, banner text, context, `content_sha256` over caption + images).
`--record` appends the post to `history.json`, which drives rotation; the weekly workflow will use it.

## Photos (what makes the banner look real)
Tried in this order (`photos.py`); the background used is saved as `out/<date>/background.jpg`:
1. `assets/photos/<topic_id>/`, `assets/photos/<service>/` (cleaning, disposal, moving) or
   `assets/photos/common/`: the owner's own photos (best). Portrait, at least 1200 px wide.
   The repo is public: no customers, faces without consent, addresses or house numbers.
2. Pexels: real stock photos, free API key in `PEXELS_API_KEY` (new keys paused since Dec 2026).
3. Pixabay: real stock photos, free API key in `PIXABAY_API_KEY` (pixabay.com/api/docs, shown after login).
   Searched with the topic's `photo_queries` (short terms, tried in order). Results are scored by
   their tags: textures, churches, people, clutter etc. are dropped, interior/cleaning tags win,
   and photos used in the last ~26 recorded posts are skipped. Commercial use allowed, no attribution required.
4. Gemini image (`config.json` → `photos.gemini_image.enabled`): photorealistic AI background from the
   topic's `image_scene`, never with text. NOT free (about USD 0.04 per image, needs billing on the
   Google project), so it is off by default.
5. Nothing found: a "sparkling clean glass" brand graphic.

## Publishing (step 3)
```
python generate.py --stage                 # writes ../pending/<id>.json + ../docs/posts/<id>/{feed,story}-<hash>.jpg
python publish.py <id> --approved-hash <sha256> --dry-run   # all checks, posts nothing
python publish.py <id> --approved-hash <sha256>             # Facebook (upload) + Instagram (public URL)
```
`.github/workflows/publish.yml` runs the same on `workflow_dispatch` (inputs: post ID + the hash the
owner approved). It refuses anything whose caption/banners changed since staging, never posts twice
(each platform is recorded right after it succeeds) and commits the status back to `pending/<id>.json`.

## Review from the app (step 4)
The Android app (`../android/`) shows the staged post, recomputes the content hash on the phone and
starts one of two workflows with the owner's fine-grained token (Actions: read and write only):
- **Approve** → `publish.yml` (post ID + hash).
- **Edit / Regenerate / Reject** → `review.yml`, which runs `review.py`:
```
python review.py <id> --expected-hash <sha256> reject
python review.py <id> --expected-hash <sha256> regenerate --what both|text|photo
REVIEW_EDITS='{"headline": "..."}' python review.py <id> --expected-hash <sha256> edit
```
Edits go through the same validator as Gemini output, the banners are re-rendered (with the stored
background in `pending/backgrounds/<id>.jpg`) and the result is a new revision that again waits for
approval. A stale hash (the post changed since the app loaded it) or a published post is refused.
Banner file names carry a content hash, so a new revision never shows a cached old image.
Both workflows share one `concurrency` group and always work on the current tip of `main`.

## Weekly run + push (step 5)
`.github/workflows/generate.yml` runs every Monday 05:17 UTC (06:17/07:17 Swiss time; GitHub may be
10–30 min late) and on demand (Actions → generate → Run workflow, optional date and "force"):
1. `generate.py --date <today> --stage --record` → commits `pending/`, `docs/posts/`, `history.json`
2. `pages.yml` deploys the banners to GitHub Pages
3. `notify.py <id>` sends a push to the app: topic `nnclean-posts`, payload = post ID only

The weekly commit keeps the repo active, so GitHub doesn't disable the schedule after 60 days.
```
python notify.py 2027-03-15 --dry-run      # show the FCM message
FIREBASE_SERVICE_ACCOUNT="$(cat key.json)" python notify.py 2027-03-15
```
Without `FIREBASE_SERVICE_ACCOUNT` the push is skipped with a warning; the draft is still in the app.

### Firebase setup (once, free Spark plan)
1. console.firebase.google.com → **Add project** (Google Analytics: off).
2. Project settings → **Add app → Android**, package name `ch.nnclean.approve` → download
   `google-services.json` → save as `android/app/google-services.json` (git-ignored) → rebuild the APK.
   Without that file the app works, just without push.
3. Project settings → Cloud Messaging: **Firebase Cloud Messaging API (V1)** must be enabled.
4. Sender key with minimal rights: console.cloud.google.com (same project) → IAM & Admin → Service
   Accounts → **Create** `fcm-sender` → role **Firebase Cloud Messaging API Admin** only → Keys → Add
   key → JSON. Don't use the default `firebase-adminsdk` account (far more rights).
5. GitHub → Settings → Secrets → Actions → `FIREBASE_SERVICE_ACCOUNT` = the whole JSON file content.
   Then delete the downloaded key file. If it ever leaks: delete that key in the Cloud console.
6. Test: Actions → generate → Run workflow (a date, "force" on) → the phone should ring.

### Facebook + Instagram setup (once)
1. **Instagram**: switch the Instagram account to a professional (Business/Creator) account and link it
   to the Facebook Page (Instagram app: Settings → Account type and tools / Linked accounts).
2. **Meta app**: developers.facebook.com → My Apps → Create app (type *Business*). Keep it in
   development mode; the owner stays the only admin. Turn on 2FA for the Facebook account.
3. **Token**: Graph API Explorer → select the app → add permissions `pages_show_list`,
   `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish` →
   Generate Access Token. Then Access Token Debugger → paste it → **Extend Access Token**.
4. `python meta_setup.py` → paste the long-lived token (hidden prompt). It prints `META_PAGE_ID`,
   `META_IG_USER_ID` and, on request, the never-expiring Page token `META_PAGE_TOKEN`.
5. **GitHub Secrets** (repo → Settings → Secrets and variables → Actions): `META_PAGE_ID`,
   `META_IG_USER_ID`, `META_PAGE_TOKEN`, and optionally `META_APP_SECRET` (App settings → Basic) after
   enabling *Require App Secret* (App settings → Advanced).
6. **GitHub Pages**: Settings → Pages → Source: **GitHub Actions** (not "Deploy from branch": pushes made
   by workflows don't trigger branch builds). `pages.yml` deploys `docs/` after every new draft or
   revision. Put the site URL + `/posts` into `config.json` → `storage.public_base_url`
   (e.g. `https://<user>.github.io/<repo>/posts`). Instagram downloads the image from there.
7. Revoke access any time: Facebook → Settings → Business Integrations, then delete the secret.

## Holiday greetings (Weihnachten, Neujahr, Ostern, 1. August)
Configured in `config.json` → `greetings` (dates, fixed fallback texts, photo searches, publish time).
- **Draft:** the Monday run also stages every greeting 1–7 days ahead as `pending/<date>-1.json`
  (`greetings.py`; Gemini writes a warm greeting, no offer; the same validator applies).
  To make one now: Actions → generate → Run workflow with **greetings_only** ticked.
- **Banner:** its own layout: the photo over the whole banner, centred greeting, "Ihr nnclean-Team",
  footer "Herzlichen Dank für Ihr Vertrauen!". Own photos: `assets/photos/<occasion id>/`.
- **Approve before the day** → status `scheduled` (the hash the owner approved is recorded).
  `publish.yml`'s schedule (greeting days only) runs `publish.py --due` and posts it at 08:00 Swiss
  time after re-checking the content against that approval. Edit / Regenerate / Reject still work
  until then; any change needs a new approval.
- **Approve on the day after 08:00** → published at once. After the next day (`late_days`) it is
  never posted (status `expired`), so a Christmas greeting can't go out in January.
```
python greetings.py --list                                  # next date of each greeting
python greetings.py --date 2026-12-22 --offline             # preview due greetings in out/
```
New occasion: add it to `greetings.occasions`, and its day to the cron in `publish.yml`
(`tests/test_greetings.py` fails until the schedule covers it).

## Files
| File | Purpose |
|---|---|
| `config.json` | language, contact, service area, services (weights, ribbon, "Unsere Leistungen" items, default highlights), content types, banner copy, limits, Gemini model |
| `seasonal_calendar.json` | topics with date windows, priority, allowed facts, fallback banner text |
| `assets/brand.json` | colours, fonts (Montserrat, Kaushan Script), season decorations, logo |
| `context.py` | date/season, Nager.Date holidays (canton filter), Open-Meteo weather, weighted rotation |
| `prompt.py` / `gemini.py` | prompt (external data in a marked data block), REST call, retry with validator feedback |
| `validate.py` | ß→ss, lengths, no URLs/phones/emails/prices/du-form/painting, German check, icon allowlist |
| `banner.py` | flyer layout: curved photo panel, logo, headline + script accent, ribbon, CTA badge, services row, benefits card, contact footer |
| `photos.py` | photo library, Pexels, Pixabay (tag-scored), optional Gemini image |
| `store.py` | pending posts (`pending/`), Pages images (`docs/posts/`), content hash, status flow |
| `publish.py` | verified, idempotent Facebook + Instagram publishing (Graph API) |
| `greetings.py` | holiday greetings: dates (Easter calculated), greeting text, staging, publish window |
| `review.py` | reject / edit / regenerate a staged post (run by `review.yml` from the app) |
| `notify.py` | FCM push "new draft" (topic message, post ID only) |
| `meta_setup.py` | one-time lookup of Page ID, Instagram ID and Page token |
| `prepare_logo.py` | rebuilds `assets/logo-mark.png` (logo without the "Maler, Gipser" tagline) |
| `prepare_icons.py` | renders the Material Symbols icons used in config into `assets/icons/` |

Secrets are read from the environment only (`GEMINI_API_KEY`, `PEXELS_API_KEY`, `PIXABAY_API_KEY`,
`FIREBASE_SERVICE_ACCOUNT`, the `META_*` values)
and sent in request headers. Exception: Pixabay only accepts its key in the URL, so those
requests are never logged and their errors are reported without the URL.
