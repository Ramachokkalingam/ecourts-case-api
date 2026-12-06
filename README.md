# ecourts-case-api

A small cloud API that returns case status from India's eCourts district court portal (services.ecourts.gov.in). The portal has no public API, so this project replays the requests the browser makes: the session cookie, the rotating `app_token`, and the securimage captcha. It runs on AWS Lambda behind API Gateway.

## Status: read this first

Every portal endpoint is marked `pending_capture`.

I worked out the request flow by reading the portal's public JavaScript on 6 December 2026. That shows what the browser sends. It does not prove what the server sends back, so no response shape counts as confirmed yet. Until a real capture confirms them:

- **Live mode** answers `501 pending_capture` and lists the endpoints that still need confirming. It never returns data it can't stand behind.
- **Sandbox mode** runs the whole flow end to end on hand-written fixtures. Every sandbox response says `"data_source": "sandbox:synthetic"` and carries a warning, so nobody can mistake it for a real case.

To move an endpoint to `verified`, capture it, turn the capture into a redacted fixture, and add a test that parses it. [CAPTURE.md](CAPTURE.md) walks through the steps. [NOTES.md](NOTES.md) is the verification log.

| Endpoint | Route | Status |
|---|---|---|
| landing | GET `?p=casestatus/index` | pending_capture |
| captcha_image | GET `vendor/securimage/securimage_show.php` | pending_capture |
| fill_district | POST `?p=casestatus/fillDistrict` | pending_capture |
| fill_complex | POST `?p=casestatus/fillcomplex` | pending_capture |
| fill_establishment | POST `?p=casestatus/fillCourtEstablishment` | pending_capture |
| fill_case_type | POST `?p=casestatus/fillCaseType` | pending_capture |
| submit_case_no | POST `?p=casestatus/submitCaseNo` | pending_capture |

## What the portal's JavaScript shows

From `components.js` (the `ajaxCall()` helper), `searchByCaseStatus.js` and `common_header.js`:

- Every AJAX call is a `POST` to `{base}/?p=<route>` with the form fields plus `ajax_req=true` and the current `app_token`.
- Each call also sends two custom headers, `delimeter` and `D7wf43g`, both set to `dygg3487rf`.
- Every JSON response carries a new `app_token`, and the next request has to use it. On some error responses the new token is the part of the body after `#####`.
- The captcha is securimage. Its image is tied to the PHP session cookie, so it has to be fetched with the same session that submits the search.
- `submitCaseNo` answers `status: 0` when the captcha is wrong and `status: 1` with a `case_data` HTML block when it works.
- The case-number form sends `case_type` and `rgyear` twice. The client copies that exactly.

## How it works

```
client ── API key ──> API Gateway ──> Lambda: handler.py
                                        │
                                        ├─ CaseService ── registry check (501 if pending, in live mode)
                                        │      └─ ECourtsDistrictAdapter ── EcourtsClient ──> eCourts portal
                                        │                                     (cookie, app_token, captcha)
                                        ├─ DynamoDB   portal session (cookies + current token), optimistic lock
                                        ├─ S3         order PDFs too big for a 6 MB response, via presigned URL
                                        ├─ SSM        secrets, loaded once per cold start and masked in logs
                                        └─ CloudWatch JSON logs with tokens, cookies and captcha answers removed
```

| Module | What it does |
|---|---|
| `registry.py` + `portals/*.yaml` | Every endpoint with its route, request fields, evidence and status |
| `client.py` | Replays the browser requests: throttling, token rotation, block detection |
| `adapter.py` | The case search flow, with captcha retry. Refuses to run on unverified endpoints in live mode |
| `parsing.py` | Finds the token, and returns tables as plain rows without naming fields it hasn't seen |
| `sandbox.py` | A stand-in HTTP session that serves fixtures and reports where they came from |
| `handler.py` | Lambda entry point. Handles REST (v1) and HTTP API (v2) events |
| `storage.py` | DynamoDB session store and S3 PDF store |
| `pdf.py` | PyMuPDF text extraction. Chooses inline base64 or an S3 link to stay under 6 MB |
| `logging_setup.py`, `secret_params.py` | Log redaction, and SSM secrets |
| `cli.py` (`ecourts-probe`) | Runs the live flow from your machine and saves every raw response |
| `har.py` (`ecourts-har`) | Summarises a HAR and turns it into redacted fixtures |

## Run it locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest                      # 57 tests, all offline
ruff check .

ecourts-probe endpoints     # endpoint list with status
ecourts-probe --sandbox search --state 26 --dist 1 --complex 1 \
  --case-type 1 --case-no 100 --year 2024
```

Call the Lambda handler directly:

```bash
python -c "
import json
from ecourts_api.handler import lambda_handler
body = json.dumps({'state_code':'26','dist_code':'1','court_complex_code':'1',
                   'case_type':'1','case_no':'100','year':'2024'})
print(lambda_handler({'httpMethod':'POST','resource':'/cases/search','body':body}, None))
"
```

Set `MODE=live` and the same call returns 501 with the list of pending endpoints.

## Deploy

You need the AWS CLI, the SAM CLI and Docker.

```bash
sam build
sam deploy --guided            # choose Mode=sandbox for the first deploy
aws apigateway get-api-keys --include-values --query "items[0].value" --output text

curl -H "x-api-key: $KEY" "$API_URL/health"
curl -H "x-api-key: $KEY" "$API_URL/endpoints"
curl -H "x-api-key: $KEY" -X POST "$API_URL/cases/search" \
  -d '{"state_code":"26","dist_code":"1","court_complex_code":"1","case_type":"1","case_no":"100","year":"2024"}'
```

The function ships as a container image because ddddocr brings onnxruntime and OpenCV, which are too large for a zip deploy.

## API

| Route | Success | Errors |
|---|---|---|
| `GET /health` | `200 {"ok": true, "mode": ...}` | |
| `GET /endpoints` | `200` endpoint list with status and evidence | |
| `POST /cases/search` | `200` case tables, data source, captcha attempts | `400` bad input, `501` pending capture, `502` portal or captcha error, `503` blocked by the portal, `500` our bug (no details) |

## Design decisions

- **Refuse instead of guessing.** If a response shape isn't confirmed, live mode returns 501 and names the endpoints. The registry check runs before anything else, so a refused request costs no network call and no OCR model load.
- **Sessions live in DynamoDB, not in memory.** Lambda containers come and go. The `app_token` rotates on every request, so two invocations sharing a session would overwrite each other's token. Writes use a version check, and the losing write is dropped.
- **No field names until they're captured.** `case_data` comes back as plain table rows. Naming fields like "next hearing date" before seeing the real HTML would be guessing.
- **The 6 MB response limit.** Base64 makes a file about a third bigger, so PDFs that would encode past about 4.5 MB go to S3 and the API returns a 15-minute link.
- **Not open to the internet.** API Gateway requires an API key, with a usage plan of 1 request per second. The S3 bucket blocks public access, and its objects expire after a day.
- **Logs can't leak secrets.** A logging filter masks tokens, cookies, captcha answers and any value loaded from SSM before anything reaches CloudWatch. Unexpected errors return a request ID and nothing else.
- **A 403 or 429 is reported, not retried.** It usually means a different IP or a slower rate is needed, not more code.

## Adding another portal

1. Write `portals/<name>.yaml` with its endpoints, all `pending_capture`.
2. Subclass `PortalAdapter`: list the endpoints the flow needs and build the search form.
3. Register the class in `ADAPTERS`.
4. Capture, add fixtures and tests, then mark endpoints verified.

## Rules this project follows

- It only reads public case status. It never logs in and never files or submits anything.
- It waits at least 2 seconds between requests to the portal.
- It stops and reports when the portal answers 403 or 429.
- HAR files and probe captures are git-ignored, because they hold live cookies.
- Fixtures are checked for personal data before they're committed.

## License

MIT
