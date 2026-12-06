# How to verify an endpoint

An endpoint moves from `pending_capture` to `verified` only when all four of these exist:

1. A real capture of its response (a HAR or an `ecourts-probe` run).
2. A redacted fixture made from that capture.
3. A test that parses the fixture.
4. A line in NOTES.md saying what you checked and when.

## 1. Capture the browser flow

1. Open https://services.ecourts.gov.in/ecourtindia_v6/?p=casestatus/index in Chrome.
2. Open DevTools (F12), go to the **Network** tab, and tick **Preserve log**.
3. Choose a state, district and court complex, then pick the **Case Number** tab.
4. Enter a case you are allowed to look up, type the captcha, and press Go.
5. Enter one wrong captcha on purpose too. That captures the `status: 0` response.
6. Right-click in the request list and choose **Save all as HAR with content**.

Save the file outside the repo, or in `captures/`, which git ignores. A HAR contains your cookies.

## 2. Read the capture

```bash
ecourts-har summarize ~/captures/casestatus.har
```

For each request, check these against `portals/ecourts_district.yaml`:

- Is the route the same?
- Are the form fields the same, in the same order? Look for the duplicated `case_type` and `rgyear`.
- Which cookie does the landing page set? Write its name in the YAML notes.
- Where does the first `app_token` come from: a hidden input, or the links?
- What keys does each JSON response have? (`summarize` prints the shape.)
- Did the custom headers `delimeter` and `D7wf43g` go out? HAR request headers show them.

If anything differs, fix the code, not the capture.

## 3. Replay it from Python

```bash
ecourts-probe search --state 26 --dist 1 --complex 1 --case-type 1 --case-no 100 --year 2024
```

The default solver asks you to type the captcha. Every raw response is saved under `captures/<timestamp>/`, with `requests.jsonl` listing what was sent (secrets masked). If the browser works but the script gets a 403, compare headers between the HAR and `requests.jsonl` before writing any more code.

## 4. Turn the capture into fixtures

```bash
ecourts-har fixtures ~/captures/casestatus.har --out src/ecourts_api/fixtures/ecourts_district_real
```

Real `app_token` values are swapped for placeholders and cookies are dropped. Party names and addresses are not removed automatically. Open every file and remove personal data by hand before you commit it.

## 5. Write the test, then flip the status

Add a test that loads the new fixtures with `FixtureSession` and checks the result. Once it passes, change the endpoint's `status` to `verified` in the YAML and add evidence such as `"HAR 2026-12-10, fixtures/ecourts_district_real/submit_case_no_1.json"`.

`tests/test_registry.py::test_nothing_is_verified_until_captured` will now fail. That's intended. Update it to list the endpoints you verified, so a status change always shows up in review.

Only once `submit_case_no` is verified should you write field-level parsing for `case_data`, based on what the fixture actually contains.
