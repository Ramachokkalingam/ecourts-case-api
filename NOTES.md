# Notes

## Verification log

| Date | Endpoint | What was checked | Result |
|---|---|---|---|
| 2026-12-06 | all | Read the page HTML, `components.js`, `searchByCaseStatus.js` and `common_header.js` | Request shapes documented. Responses not captured. All endpoints left `pending_capture`. |

Add a row each time you capture something.

## Open questions

- Which cookie holds the session? The page uses PHP, so probably a `*SESSID` cookie, but the HAR will tell.
- Is the first `app_token` in a hidden input or only in links? The scraped page showed it only in links. The client checks both.
- Does `securimage_show.php` need a `Referer`? The client sends one to be safe.
- How accurate is ddddocr on this captcha? Measure it over about 50 tries before trusting it.
- Does the portal block cloud IP ranges, such as AWS Mumbai? Test from Lambda before relying on it.

## Bugs caught by checking the work

- **Live mode returned 500 instead of 501.** The service built the captcha solver (which loads the ddddocr model) before it checked the registry. With ddddocr not installed, an honest "not verified yet" turned into a crash. Found by installing the package fresh and calling the handler, not by the unit tests, which injected a solver. Fixed by checking the registry first. Regression test: `test_live_501_comes_before_loading_the_captcha_model`.

- **CI failed on the first push: the captcha fixture was missing.** The `.gitignore` rule `captcha.png` (meant for the probe's scratch image) also ignored `src/ecourts_api/fixtures/ecourts_district/captcha.png`. Tests passed locally because the file was on disk. Fixed by anchoring the rule to the repo root (`/captcha.png`). Lesson: run the tests from a fresh clone before pushing, not from the working folder.

## Built with an AI coding agent

I used an AI coding agent to draft parts of this project. These are the places I would not trust without checking line by line:

- `client._recover_token_from_error`: it copies both error branches of `ajaxCall()` (the `#####` split, then the `"app_token":"` split). Neither has been seen in a real response yet. When parsing fails, the request still raises an error even if a token was recovered. That's deliberate, so check that it's the behaviour you want.
- `ECourtsDistrictAdapter.build_form`: the field order and duplicate fields come from reading the JS. Only a HAR confirms what jQuery's `serialize()` really sends.
- The session-resume path: it retries once with a fresh session after any `PortalError`. That might hide a real error. Check it against an actual expired-session response.
- `DynamoSessionStore`: the version check is tested against a fake client, not against real DynamoDB.
- The Dockerfile and `template.yaml` pass `cfn-lint` but have not been deployed yet.
