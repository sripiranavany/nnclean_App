# nnclean Freigabe (Android approval app, build steps 4–6)

Kotlin + Jetpack Compose. The owner sees the weekly draft exactly as it will be published and
taps **Freigeben** (approve), **Text bearbeiten** (edit), **Neuer Text / Neues Bild / Alles neu**
(regenerate) or **Ablehnen** (reject). The app has no server of its own: it reads the public repo and
starts GitHub workflows.

| Button | GitHub call | Workflow |
|---|---|---|
| Freigeben | `POST /actions/workflows/publish.yml/dispatches` (post ID + hash) | `publish.yml` → Facebook + Instagram |
| Bearbeiten / Neu / Ablehnen | `POST /actions/workflows/review.yml/dispatches` | `review.yml` → `generator/review.py` |
| list / preview | `GET /contents/pending/…`, `GET /contents/docs/posts/…` (raw) | – |

**The hash check:** the app downloads the caption and both banners, recomputes the SHA-256
(same algorithm as `generator/store.py`, checked by a shared test vector) and only enables the buttons
if it matches the stored `content_sha256`. Approve sends the hash computed on the phone; the publish
workflow refuses to post anything else. The first 12 characters are shown as the "Prüfcode".

## Build
Needs a JDK 17+ (with `javac`) and the Android SDK (platform `android-37.2`).
```
cd android
echo "sdk.dir=$HOME/Android/Sdk" > local.properties      # git-ignored
./gradlew testDebugUnitTest      # unit tests
./gradlew assembleDebug          # app/build/outputs/apk/debug/app-debug.apk
./gradlew assembleRelease        # R8-minified; signed only if a release key is configured
```
On this machine: `JAVA_HOME=~/Android/jdk ANDROID_HOME=~/Android/Sdk ./gradlew …`
(Temurin 21 and the SDK were installed there; delete `~/Android` to remove them).

### Release signing (keystore OUTSIDE the repo)
```
keytool -genkeypair -v -keystore ~/keys/nnclean-release.jks -alias nnclean -keyalg RSA -keysize 4096 -validity 10000
```
Then in `~/.gradle/gradle.properties` (your home folder, never in the repo):
```
nncleanKeystore=/home/<you>/keys/nnclean-release.jks
nncleanKeystorePassword=…
nncleanKeyAlias=nnclean
nncleanKeyPassword=…
```
`./gradlew assembleRelease` → `app/build/outputs/apk/release/app-release.apk`. Back up the keystore
(password manager / USB stick): without it you cannot update the installed app.

### Install on the owner's phone (sideload)
Phone: Settings → About → tap *Build number* 7× → Developer options → USB debugging.
```
~/Android/Sdk/platform-tools/adb install -r app/build/outputs/apk/release/app-release.apk
```
Or send the APK file to the phone and open it (allow "install unknown apps" for that one app only).
Only install APKs you built and signed yourself.

## First start: GitHub token
GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate:
- Resource owner: the account that owns the repo; **Repository access: Only select repositories** → this repo
- **Repository permissions → Actions: Read and write**. Nothing else (Metadata: read is added automatically).
- Expiration: 90 days. The app shows the expiry date in the settings; create a new token before then.

In the app: user/organisation, repository name, branch `main`, paste the token → *Prüfen und speichern*.
The app checks the token can see both workflows. Classic tokens (`ghp_…`) are refused.

## Push notifications (step 5)
With `app/google-services.json` (from the Firebase console, git-ignored; setup in
`generator/README.md` → "Firebase setup") the build includes Firebase Cloud Messaging. The app then
subscribes to the topic `nnclean-posts`, asks for the notification permission (Android 13+) and the
Monday push opens the new draft directly. The message carries only the post ID, which is validated;
it can open a preview and nothing else. No device token is stored anywhere. Firebase Analytics and the
advertising ID are not used. Without the file the app builds and works the same, just without push.

## WhatsApp Status (step 6)
WhatsApp has no API for Status. Once a post is published (or partly published), its screen shows
**In WhatsApp Business Status teilen** / **In WhatsApp Status teilen** (only the installed apps, Business
first). The button hands the 1080x1920 story banner to WhatsApp; there the owner picks **Mein Status**
and sends. Details:
- only the exact, hash-checked bytes the app downloaded are shared, and only for approved posts;
- the file goes through a `FileProvider` from a private cache folder (`cache/share/`, one file at a
  time): no storage permission, no copy in the gallery;
- `<queries>` lists only the two WhatsApp packages (Android 11+ package visibility);
- "Mit anderer App teilen …" opens the normal Android share sheet (e.g. no WhatsApp on the phone);
- "Bereits geteilt" is only remembered on the phone (WhatsApp doesn't report back).

## Daily report (Tagesrapport)
A daily reminder opens a form (Datum, Tätigkeit, Rechnungsbeleg/-betrag, Barzahlung, Mitarbeit in
Stunden); each entry becomes a row in the owner's private Google Sheet. Setup: [sheets/README.md](../sheets/README.md).
- Two tabs: **Rapport** (entries) and **Beiträge** (social posts). Rapport shows whether today already has
  an entry and lists the last 31 days, read live from the sheet. View only: corrections are made in the sheet.
- The app talks directly to the sheet's Apps Script, never through GitHub (public repo).
- The reminder is a local alarm: default 18:00, adjustable, no Firebase needed. It is
  skipped if an entry for today was already saved. If it never appears, exclude
  the app from the phone's battery optimisation.
- It works without a GitHub token, so a staff phone can use only this part.
- Without a connection the form keeps its content; sending again never creates a duplicate row.

## Security (CLAUDE.md requirements)
- Token: entered at first run, encrypted with an AES-256-GCM key in the **Android Keystore**, ciphertext
  in private SharedPreferences. Never logged (release builds also strip `android.util.Log`), never in a
  URL, only in the `Authorization` header. The settings screen is `FLAG_SECURE` (no screenshots).
- `allowBackup=false` plus backup / device-transfer exclusions; HTTPS only (`usesCleartextTraffic=false`,
  network security config trusting system CAs only); no `https → http` redirects.
- Release: R8 minify + resource shrinking; keystore never in the repo (`.gitignore`: `*.jks`, `*.keystore`,
  `local.properties`, `google-services.json`, …).
- Everything the app reads from the repo is treated as untrusted: post IDs and image names are checked
  against strict patterns before they become URL path segments, file size is capped.
- No secrets in the app or this folder: the Gemini/Meta/Pixabay keys exist only as GitHub Secrets.

## Code
| File | Purpose |
|---|---|
| `data/GitHubClient.kt` | the only network calls (contents, workflow dispatch, runs) |
| `data/ContentHash.kt` | hash identical to `generator/store.py` |
| `data/TokenStore.kt` | Keystore-encrypted token, fine-grained-token check |
| `data/Models.kt` | `pending/<id>.json` model, status rules, ID/name validation |
| `ui/AppViewModel.kt` | state, loading, approve / edit / regenerate / reject |
| `ui/Screens.kt` | settings, list (+ recent workflow runs), preview, edit screen |
| `push/Push.kt` | FCM topic subscription, notification channel, notification tap → post |
| `report/Report.kt` | report entry, validation, settings on the phone |
| `report/ReportClient.kt` | the only calls to the Google Sheet's web app |
| `report/Reminder.kt` | daily alarm and notification |
| `ui/ReportViewModel.kt`, `ui/ReportScreens.kt` | report list, form and settings |
| `share/WhatsAppShare.kt` | WhatsApp (Business) Status share Intent via FileProvider |

All six build steps are in place.
