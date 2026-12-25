# Tagesrapport: Google Sheet setup

The Android app reminds you every day and sends each entry directly to **your private Google Sheet**:

```
Android app --HTTPS + access key--> Apps Script (runs as you) --> your Google Sheet
```

Nothing goes through GitHub: this repo is public, the report data is not. Do not commit the sheet's
URL, the web app URL or the access key.

| Column | From the app |
|---|---|
| No | assigned by the script (highest number + 1) |
| Datum | date, today by default |
| Tätigkeit | description of the work (required) |
| Rechnungsbeleg / Rechnungsbetrag | receipt number (text) or amount (number) |
| Barzahlung | amount in CHF |
| Mitarbeit (Std) | hours, e.g. 7.5 |
| ID (hidden) | lets the app send again after a lost connection without a duplicate row |

## Setup (once, on a computer)
1. Create a new sheet at https://sheets.new and give it a name. Keep it private: share it only with
   people who may read the reports. Anyone with **edit** access can also open the script and its key.
2. **Extensions → Apps Script**. Delete the sample code, paste all of [Code.gs](Code.gs), save.
3. Choose the function `setup` in the toolbar and press **Run**. Google asks for permission to
   this one spreadsheet (if it says *all* your spreadsheets, stop: the `@OnlyCurrentDoc` line is missing); it is your own script, so it shows "unverified app" → *Advanced* → *Go to …*.
4. The **execution log** shows the 64-character access key. The tab `Tagesrapport` now exists.
5. **Deploy → New deployment → Web app**: *Execute as* **Me**, *Who has access* **Anyone**. Copy the
   web app URL (ends in `/exec`).
6. In the app: tab **Rapport** (works without a GitHub token) → paste URL and key → **Prüfen und speichern** → choose the reminder time.

Send URL and key to the phone privately (e.g. a password manager), not in a group chat.

After changing `Code.gs`: **Deploy → Manage deployments → Edit → Version: New version → Deploy**. The URL
and the key stay the same. (*New deployment* would create a different URL.)

## Security
- "Anyone" means anyone can *reach* the address, because the app has no Google login. Without the
  key the script refuses every request. The sheet itself stays private.
- The key can add an entry, replace one whose random ID is known, and read the entries of the last
  31 days (`LIST_DAYS`), which the app shows as a list. It cannot read anything older or any other tab.
- The key is stored in the Script Properties and, encrypted with the Android Keystore, on the phone.
- Text is stored as text, so an entry like `=IMPORTXML(…)` never runs as a formula.
- **Phone lost or key seen by someone:** run `rotateKey` in the script editor, enter the new key in the app.
- Use 2-step verification on the Google account that owns the sheet.
