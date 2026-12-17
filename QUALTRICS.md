# Connecting the existing six-page survey

This is a future integration plan. The files do not change a survey or create a workflow. Start on a copy in test mode. Use the actual HTTPS service origin. Match the exact field and group names against the current survey before connecting.

The machine-readable [stage plan](qualtrics_plan.json) contains the request bodies, response maps, reset fields and required checks. It is a reference file, not a QSF import. [Field list](qualtrics_fields.tsv) describes the 57 successful response fields for the final candidate assignment. Values are case sensitive. Only the HTTP header names are case insensitive.

## Server requests

Use synchronous POST with application/json and the X-API-Key header via a server-side credential. Keep Fire and Forget off for all three survey services. Send only the fields listed in the plan. No query parameters. Use the same environment throughout the response. Preview must point to a test instance. The server does not infer survey status.

1. Before the eight-way randomizer, POST to `/session/precheck`. Use QID5 and QID7 recodes for preferred and rarely_read (1 Politics, 2 Sports, 3 Entertainment, 4 Technology). Send ResponseID as participant_id and the stable SESSION_ID as session_id. Never send PROLIFIC_PID. Only an empty session_id in test mode falls back to ResponseID. Use a distinct synthetic SESSION_ID per preview participant. The precheck returns Assignment_ID as **Precheck_ID**. A completed session or a changed profile cannot get a new list.
2. After Group is set and before order randomization, POST to `/session/reserve` with precheck_id and group. The eight group names combine Hedonic or Utilitarian, LowU or HighU, and LowP or HighP using underscores. Overwrite all 57 targets with this response. Keep Assignment_ID under its own name. The first reservation pins the group and all 12 candidates.
3. Use the existing six-slot mapping. Order_ID A through O identifies the minority positions in lexicographic order from (1,2) to (5,6). In LowP these positions are cross-topic. In HighP they are regular. After mapping, POST to `/session/confirm-list` with assignment_id, group, order_id and read_01_id through read_06_id. The service validates the proposal against the 12 candidates and returns the original group and the first confirmed order. In both attempts map Group, Order_ID and all 24 __js_Read fields back into the survey, in addition to the three confirmation fields. Do not reset those 26 inputs before sending. Require List_Status ok, List_Count 6, a nonempty Display_Token and all six articles before entering a reading branch. Randomizer proposals on a fresh response for the same session do not determine the final condition.

## Failure branches to implement in Survey Flow

- Before every attempt clear only that stage's reset_before_attempt targets, including the previous status. Preserve upstream input IDs, profile, group and order. Record any diagnostic fields separately.
- Require every required_nonempty value and every required_equal check from the plan. Both candidate responses must have Recommendation_Status ok, matching Deployment_ID and Pool_SHA256, Returned_Count 12 and 12 complete article records. Check all six mapped ID, title, text and topic sets before showing the first reading page.
- On a timeout, empty or incomplete response, HTTP 408, 429 or 5xx, retry once with identical inputs. Never rerun a randomizer. The error body uses Status error, Error_Code and Error_Message. If the survey does not expose a failed HTTP response body, use a missing-response code. Invalid input, authentication failure, conflict or expiry require investigation.
- On persistent failure set PT02_Tech_Error, PT02_Failed_Step, PT02_Retry_Step and PT02_Error_Code. Route to a separate technical exit before reading. Keep this exit separate from completion and eligibility screen-outs. Do not fill blank articles or reroute the participant to a different profile.
- Validate missing fields, wrong version, timeout, retry and technical exit on the survey copy. No branches are installed by this service.

## Page receipts and submission

Predeclare the six page_receipts fields from the plan. Copy [reader.js](reader.js) into the JavaScript editor after the existing reader code on all six reading questions in each of the eight branches. Replace only the HTTPS service origin placeholder. Keep the existing piped references. The integration assumes the current .sx-reader markup and English position text. Never include a server key. Confirm the survey permits cross-origin requests to the service, the actual frame origin is allowed, and the token and article ID pipes resolve in that frame. Check real devices as well as Preview.

The browser sends a POST to `/exposure` after the card intersects the viewport in a visible tab and contains a title and body. It sends a signed display token, numeric position, article ID and SHA-256 of whitespace-normalized title, newline and body. A client timeout is four seconds with one transient retry. Page progression remains independent. Optional log values include OK, CONFIG_ERROR, REJECTED_<status> and UNCONFIRMED. Browser restrictions or fast navigation can prevent delivery. A rejected or missing report never increments the count.

In a survey response workflow use newly recorded, complete main responses only. Exclude imported, incomplete, duplicate, screened-out and technical exits. Require the correct response status (Preview for test, Normal for live), matching deployment and material checksum, a successful six-slot confirmation, a nonempty final Assignment_ID and a main completion flag set after all required sections. Send `/complete` a JSON object with just assignment_id from the event, using the matching server credential. Expect Completion_Status COMPLETED. Shown_Count below 6 sets Review_Required to 1. Check again after any late reports. Completion is idempotent and does not approve or pay participants.

## Acceptance checks before live use

- In a new test namespace verify readiness and zero initial counts. Confirm a precheck changes no counts and a reservation holds six slots.
- Complete one test for each group. Check the six positions against the Qualtrics export. Reload a page, verify no double count and confirm submission in the workflow run history and dashboard.
- Exit a separate test after two visible articles. Verify only two display receipts remain after the other holds expire. Test a blocked request and check the gap report.
- Compare the anonymous response identifiers, article IDs and order with both CSV exports. Review zero-display assignments and any submitted gaps individually. Do not use the test namespace for the live run.
