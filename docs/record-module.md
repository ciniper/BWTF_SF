> Current mobile flow: drafts save silently after a typing pause and when backgrounded. There is no save button, draft status, or storage-error message. Restoration uses the existing browser database, and serialized writes protect upload plans from stale autosaves. Storage failures do not block submission. Mobile keyboard resize and success-panel fixes remain enabled. Keep original photos until submission succeeds.

# Record — BWTF-4

Branch: `design/record`. Entry point: `/learn/record`, next to Collect in Learn.

The form has two steps. **Choose the spot** includes the registry dropdown and
satellite selection map, followed by **The site itself** or **Parking & access**.
Access can serve additional sites. Sampling sites and outfalls remain separate.
**Add your photos** gives each photo its own photographer, photo date,
observations and optional precise coordinates. New photos copy the previous
photo's photographer/date, never its location or observations.

Each photo opens a separate satellite map with a fixed crosshair. Volunteers can
move the map, start from device GPS, or enter coordinates manually. GPS only runs
on button click and must be confirmed; it is the current device location, not
an older photo's capture location. A pinned, locally served exifr 7.1.3 reader extracts EXIF capture date and GPS
on the device when each image is added, without uploading it. DateTimeOriginal
is preferred over CreateDate; calendar dates are preserved without UTC shifting.
Invalid/future dates and invalid coordinates are ignored. Missing or unreadable
metadata keeps the editable suggested date and leaves location empty. The original
image bytes are unchanged. Imported GPS is labeled as the camera position, with
source `exif`; volunteers can adjust or remove it. Unsupported metadata formats
fall back to manual entry. Coordinates are saved per photo, with source and GPS accuracy where
available. Existing site positions remain unchanged; photo positions are
suggestions for review. Access photos never inherit site coordinates. New spots
require a position on at least one photo and sampling/outfall classification.
There is no coordinator approval interface yet.

Version 2 local drafts retain per-photo fields. Version 1 drafts restore their
shared photographer/date and optional location into photo cards, preserving
legacy report notes. Already signed upload plans keep their original metadata.
There are no conditions fields. Existing Collect pins take precedence over city
monitoring coordinates for the four volunteer sites. Unknown pipe type remains
unverified; a volunteer classification does not change the canonical registry.

## Google connection

The connected Google Drive tool in Codex is not an application credential. The
website needs its own authorized Google OAuth identity with write access to the
collection folder and destination Sheet. Credentials remain on the server.
Configure these environment variables in the intended local/preview environment:

- `FLASK_SECRET_KEY`: stable, random session/signing key (at least 32 random bytes).
- Submissions are public; `RECORD_ACCESS_CODE` is no longer used. CSRF, signed upload plans, file validation, and the separate coordinator Admin gate remain.
  This is separate from Admin access. Distribute it only to participating volunteers.
- `RECORD_GOOGLE_CLIENT_ID` and `RECORD_GOOGLE_CLIENT_SECRET`: your OAuth application.
- `RECORD_GOOGLE_REFRESH_TOKEN`: authorized offline access for that application.
- `RECORD_SHEET_ID`: the ID of the Sheet with Reports and Photos tabs.
- `RECORD_DRIVE_ROOT_ID`: optional; defaults to the supplied Sample Site and Outfalls
  folder `1_6XC-BmAqGm58kdHzRbdvldvo4MHWq85`.

Enable Google Drive API and Google Sheets API in the OAuth application's Cloud
project. Authorize Drive and Sheets access for the Google identity that owns or
can edit the collection. Prefer `drive.file` where the target folder and Sheet
have been explicitly granted to this app via Google Picker; otherwise a broader
Drive grant needs to be deliberately authorized by the account owner. Merely
sharing a folder with a user does not grant a `drive.file` app access to it.
Never paste refresh tokens into Jira, commits, browser JavaScript, or chat.

The collection Sheet was created on December 4, 2026 through the connected Drive
account. Use this existing workbook rather than creating another:

- Sheet: https://docs.google.com/spreadsheets/d/11msZQJAhwh_BCBdPB3HuzeIENZugK7lpQoX0RNg9ETc/edit
- `RECORD_SHEET_ID=11msZQJAhwh_BCBdPB3HuzeIENZugK7lpQoX0RNg9ETc`
- Tabs: `Reports` and `Photos`, with the exact required headers in row 1.
- Parent: the collection folder above. Both tabs freeze the header and first column.
- Created 20 sampling-site folders and 34 outfall folders from the Record registry,
  plus `Unverified Spots`. Existing images remain in their existing locations.
- Public-link editing was enabled with user confirmation on December 4, 2026:
  anyone with the link is an Editor on the collection and its contents, including
  the Sheet. Google Drive requires sign-in to organize, add, and edit folder files.

For a separate test collection, with the authorized OAuth variables set, create a
dedicated Sheet once:

```sh
python -m scripts.setup_record_sheet
```

This creates a new formatted workbook with exact Reports/Photos headers, moves
it into the collection folder, and prints its ID. Set `RECORD_SHEET_ID` to that ID.
Do not run it repeatedly; it creates a new Sheet each time. If setup fails after
creation, inspect the newly created workbook before retrying. Headers are checked
before each new submission so structural changes do not silently misplace data.
The script has not been run in this task because the collection Sheet already exists.
Google OAuth credentials and the volunteer code are configured as sensitive,
branch-scoped Vercel preview variables for `design/record`.

Public OAuth information: https://bwtf-record-info.vercel.app/
Privacy policy: https://bwtf-record-info.vercel.app/privacy.html
These static pages are deployed separately from the application; their source is
in `public/record-info`. The application also serves `/learn/record/privacy`.
Google Branding points to the public information site and policy. OAuth was published with the account owner's confirmation on December 4, 2026.
The owner reauthorized afterward; Google returned a new refresh token without
a testing-expiration field. It replaces the old token in the branch-scoped
preview environment. Tokens can still be revoked; this is not a guarantee of
permanent access. Google OAuth publication is separate from app verification
and from releasing the Record website to production.

## Submission and recovery

1. Browser requests a CSRF token; volunteers submit without a passcode.
2. A local IndexedDB draft retains original files and notes before network writes.
3. The server validates fields and resolves existing coordinates from the registry.
4. A signed plan fixes the report, file IDs, destination, and SHA-256 checksums.
5. Photos upload via resumable Drive sessions in 2 MiB chunks, below the hosting
   request-body limit. No resizing or EXIF stripping occurs. Generated filenames
   contain site, date, purpose, report prefix, and sequence; original filenames
   remain in the Sheet.
6. Server verifies each Drive file's size, SHA-256, parent, name, and report hash.
7. One atomic Sheets batch appends the Reports row and Photos rows plus a unique
   developer-metadata marker. Repeating finalization does not append duplicate rows.
8. Only confirmed completion displays shared success and links to Drive and Sheets.

Folders are `Sample Sites / Site [ID]`, `Outfalls / Site [ID]`, or
`Unverified Spots / Site [ID]`. Permissions are inherited; the app does not change
sharing or publish files. Captions and photographer names accompany the images.
New spots use UUIDs and remain suggestions pending coordinator verification.
Access photos go once into `Parking & Access / Name [access-REPORT-ID]`, shared
by every site listed in that record. The existing Reports Sheet schema is kept:
Type identifies Parking & access, Notes lists related site IDs and names, and
Latitude/Longitude hold legacy report-level access positions (blank for new per-photo reports).
Site-correction Notes retain the original position and pending-review status.
Relationships are recorded in Notes for now, rather than a separate join table.

New photo rows use each photo's date and photographer; filenames and Drive
descriptions use the same individual metadata. The Photos tab appends five
columns (L:P): Observations, Latitude, Longitude, Coordinate source, GPS accuracy
(m). On the first new submission, the server appends these headers only if the
complete existing header exactly matches the legacy schema. Existing rows and
columns are retained; unexpected headers stop submission for review. Reports
remain a site/access grouping with the first photo's date and photographer as
summary values; Photos is authoritative for individual details. This schema
upgrade has been tested with mocked Google calls; it has not yet run live.

After the signed plan is saved, editing is locked; retry the same record after a
network failure. Completed files are reused. An interrupted individual file restarts
its resumable session from zero on retry. A failed Sheets write leaves verified
photos in Drive; retry completes the Sheet without recopying those photos.
Signed plans expire after six days. Expired/changed-destination drafts require
coordinator review; do not manually create another record until checking Drive.
Local drafts are browser-specific, can be cleared by the browser, and are not a
backup. The form keeps one current draft; completed records offer Start another.

## Verification and release

Targeted tests cover canonical coordinates, invalid input, auth/CSRF/origin checks,
upload size boundaries, checksum verification, incomplete uploads, atomic Sheets
writes, retry idempotency, and literal text cells (no formula interpretation).
Run `python -m pytest tests/test_record.py tests/test_collect.py -q` and
`node --check app/static/record.js` and `node --test tests/test_record_map.mjs`.

Before a release, test with a dedicated Google test folder/Sheet: existing site,
new sampling/outfall pin, shared access with and without coordinates, site correction, camera capture on a phone, multi-photo upload, interrupted upload,
repeat finalization, and lack of storage/network access. Verify actual image bytes,
Sheet rows, and sharing inheritance. Camera capture depends on device support;
HEIC originals are preserved even when the browser cannot preview them.

The user authorized a preview deployment of `design/record` on December 4, 2026.
No merge or production release has been authorized. `vercel.json` deploys
`design/**` on push.

The user authorized publishing the standalone privacy/information site on
December 4, 2026. Its public policy URL was verified without a login. This does
not release the Record application to production or merge its PR.

Live connection verification on December 4, 2026 passed using Flask's route test
client against real Google APIs: unlock, plan, resumable photo upload, checksum
verification, Reports/Photos writes, and repeated finalization without duplicate
rows. A clearly labeled synthetic setup-test image remains in the China Beach
folder, report `d1fa5c9d-c97a-4b5d-856e-ba2d15983ca2`; it is not a field observation.
The rebuilt preview (`4cd60ea`) was verified in Chrome and reports its Google
connection enabled. A second full test through the deployed HTTP API passed
unlock, upload, checksum/folder verification, and both Sheet rows with duplicate
finalization prevented (report `786ecff5-1ecf-4a3a-9627-6255b903ea62`). It also
used a clearly labeled synthetic image in China Beach. Phone camera capture
and a complete browser form submission remain separate UI checks.

Google API references used by the implementation:
- https://developers.google.com/workspace/drive/api/guides/manage-uploads
- https://developers.google.com/workspace/drive/api/reference/rest/v3/files
- https://developers.google.com/workspace/sheets/api/guides/batch
- https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.developerMetadata

## Collection coverage and compact maps

Record opens fitted to the full site collection. Reset map is
inside the map at bottom left; fitting visible sites uses 18-pixel side margins, 56 pixels above for type toggles, and 68 pixels below
markers for controls. Fractional zoom (0.1 steps) avoids rounding the fitted view
down a whole zoom level and leaving excessive empty space. Credits use an expandable 12px disclosure with Esri visible.
Photo coordinates, metadata source, GPS guidance and picker are grouped in one
Location section. Save, Cancel, and Remove share an action row above the map;
the GPS button sits next to the coordinate fields. One editable
coordinate pair replaces the manual-entry disclosure and duplicate coordinate
readouts. Collection filters preserve the current map center and zoom. Automatic tile recovery
remains enabled without a photo-map reload button.

Photo type is selected first. Site photos select one spot; access photos can
select multiple map markers or add spots using the dropdown. Selected access
spots are listed with remove controls. The first spot remains the primary report
site; additional spots retain the existing `relatedSiteIds` payload and draft
format. Removing the primary promotes the next selected spot.

Hide complete filters on the chosen category: at least one site/outfall photo in
site mode, or at least one parking/access photo in access mode. On-map sampling
spot/outfall toggles filter types. Selected spots always remain visible, and all
filters preserve the map position. Reset map fits currently visible spots.
The imagery retry button only appears after tile loading errors. Selecting a
single site shows both photo counts.
`GET /api/record/coverage` returns only per-site counts and status, cached for
60 seconds; completed writes clear the process cache. Coverage joins finalized
Reports to Photos, deduplicates photo IDs, and credits shared access to each
registry ID in the generated Serves line. Drafts and orphan Photos rows do not
count. If Sheets is unavailable or the bounded 10,000-row scan reaches its limit,
filtering is disabled rather than reporting an incomplete inventory as empty.

## Coordinator photo manager

`/alerts/photos` (Admin → Photo manager) browses finalized Record photos from
Drive and the collection Sheet. It supports site/category/review/archive filters,
search, original-file links, photo labels, photographer/date/observations edits,
coordinate edits and review, duplicate flags, and reversible archive/restore.
Archiving moves the original file from its submitted Drive folder into the collection's
shared `Archived Photos` folder. Restoring moves it back using the original
Reports row’s Drive folder. File IDs, bytes, links, and audit history are preserved.
The Sheet audit saves first; a failed Drive move reports a retryable error, and
retrying the same operation reconciles with the latest archive status without
appending a duplicate audit row. Files moved outside the managed folders are
left alone for coordinator review.
Archived photos no longer count toward Record coverage (other processes may
retain the previous count for up to the 60-second cache lifetime).

The existing coordinator Admin session is required for both the page and API;
the volunteer upload code grants no management permission. Writes also require
same-origin CSRF protection. The coordinator enters a name for the audit trail;
this shared-passphrase setup does not verify individual identities.

Edits append to a `Photo management` tab created on the first save. Each row
contains operation ID, report/photo IDs, revision, timestamp, editor, and JSON
photo details. Original Reports/Photos rows and Drive files are preserved so
upload checksums and retry metadata stay valid. Labels do not rename Drive
files. Location approval records a review only; it does not move registry pins.
Site/category associations remain as submitted. Duplicate flags are manual.
Concurrent edits claim a revision with unique Sheets developer metadata in the
same atomic batch as the audit append; stale saves fail instead of overwriting.
Retries with the same operation ID are idempotent. Do not manually reorder,
remove, or change audit rows or their developer metadata.

Drive thumbnails use the existing file sharing permissions. If a preview fails,
the original-file link remains available. Reads fail closed on unexpected
headers, malformed audit rows, or the bounded 10,000-row scan limit. The manager
lists only photos indexed by finalized Record reports, not arbitrary files placed
in Drive without corresponding Sheet rows.

Validation: Python route/store tests cover authorization, CSRF, validation,
stale edits, idempotent retries, atomic save requests, and archive/restore
coverage. Local browser testing used a synthetic in-memory Google adapter to
verify edit, review, archive, and restore flows; it did not write to live Google.
A real Google save and thumbnail check remain deployment smoke checks.


### Selection feedback and single-photo entries

Access selections zoom to bounds containing all selected spots, capped at zoom
16 to show the surrounding area. Markers use 14px category-colored dots. Selection adds a red outline without
changing the fill. Sampling markers draw above outfalls; selected markers draw
above both. Tapping markers within 20 screen pixels opens a named chooser so
overlapping sites remain individually selectable without changing coordinates. The selected
spot summary sits directly below the dropdown, above the map. Routine coverage
counts/instructions are hidden; coverage errors still explain a disabled filter.

New entries accept one photo. Additional capture/picker buttons disable until
that photo is removed. Previously saved multi-photo drafts remain intact and can
still be reviewed/submitted; backend support remains compatible with those
existing drafts. No stored photos are removed by this UI change.

HEIC/HEIF originals remain accepted for submission. When the browser cannot
display a preview, the fallback explicitly says the original can still be
submitted. This does not add HEIC conversion or change the original file.


### Four coastal zoom zones

Above the map, four optional navigation buttons use `shared.zones.ZONES`, the
same labels and sampling-station memberships as Today: Ocean Beach, Baker & China
Beach, North Beaches, and East Beaches. Outfalls use the nearest canonical
station's zone, matching Today's nearest-station fallback. Reset map returns to
the full visible collection. Buttons form a two-by-two grid on phones.

Sampling markers within 22 screen pixels of a visible outfall get a small
visual offset and a plain blue connector back to their true coordinates. Only
sample–outfall overlaps trigger this; sample–sample overlaps retain the chooser.
Layout is recalculated on zoom, pan, and filter changes. Hiding outfalls removes
the offsets and connector lines, including for selected outfalls. Type toggles
hide selected markers too, while retaining their selection in the list. Stored coordinates are never changed.

Offsets are limited to water-facing directions by zone: west for Ocean Beach,
northwest for Baker/China, north for North Beaches, and east for East Beaches.
These are display directions, not shoreline geometry or coordinate corrections.
Clicking an already-selected marker deselects it in either photo mode.


### Compact controls and photo-step reveal

The sampling/outfall legend toggles use slim 26px-high controls. Hide complete is
removed; coverage is still available in selected-site summaries and the manager.
Step two starts hidden. Next validates the chosen spot/new-spot details, reveals
the photo step, and focuses its heading. Step one stays available for corrections.
Saved drafts with photos reveal step two automatically without dropping data.

Drafts save automatically after edits and when the page is backgrounded, using a serialized IndexedDB write queue. Storage errors leave an explicit warning. After a confirmed submission, Add another photo retains the photographer and site/access selection with a fresh report ID. Coordinator connection checks read Google permissions and Sheet headers without creating test files; they do not guarantee a later upload will succeed.

Live location is opt-in via Show my location. A watch renders a distinct dot and accuracy circle, centers once, and stops on background/page exit or explicit stop. It never assigns photo coordinates. Photo capture time is read from EXIF and editable as local wall time (no UTC conversion); camera input without metadata suggests the device date/time when the camera returns. Existing uploaded images without time retain a blank time. Photos appends column Q, Photo time (local), after validating legacy 11- or 16-column headers. No original image bytes are altered.

### Drive-hosted CSD research report

Photo Manager loads the December 2026 audit on demand from the existing collection
folder. The 8.5 MB self-contained HTML stays in Drive, excluded from Git; the small
`features/learn/research_report.json` pins its file ID, byte size and SHA-256.
The report is displayed in a sandboxed iframe without same-origin access, with a
restrictive document CSP and an integrity check before rendering. Admin-only
1 MiB range requests keep individual responses below hosting payload limits.
Opening Photo Manager alone does not download the report. Failed loads can be retried
or the original opened in Drive. Updating the report requires uploading its new
bytes and updating the reviewed size/hash manifest; Drive edits do not silently
execute new content in the dashboard. This report is separate from volunteer
photo coverage and does not change site coordinates.
