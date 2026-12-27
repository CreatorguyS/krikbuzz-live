# Architecture

```mermaid
flowchart TD
  UI[Web client] -->|HTTPS API| A[FastAPI]
  UI <-->|WSS: replay + live| H[WebSocket hub / per-client queue]
  S[2.5-second simulator] -->|locked transaction| DB[(Neon PostgreSQL / local SQLite WAL)]
  A --> DB
  S -->|ball after commit| H
  S -->|background commentary| L[LLM adapter]
  L -->|validated wording / fallback| DB
  L -->|commentary update, same seq| H
  A -->|moderation / answer-key selection| L
```

## Data model
- users(id, unique email, display name, scrypt password hash, role)
- tokens(hash, user FK, expiry): opaque bearer tokens expire after seven days
- balls(seq primary key, innings, over_num, json): one durable sequenced, authoritative event per simulated delivery
- predictions(user_id, innings, over_num) composite primary key; bucket and points nullable till scoring
- chat(id, user_id, text, created)

One match has the fixed id demo. Innings are globally increasing; every two innings form a new synthetic match. The simulator runs five-over innings (or ten wickets) and ends a second innings when its chase target is reached. Opening, middle and late overs use different synthetic distributions. A wide/no-ball is modeled as one extra and no bat runs; legal deliveries alone increment overs. Strike updates derive from stored deliveries. All score facts derive from the selected innings event log; no model can write score values.

## Reconnect and ordering
1. On each simulator tick, acquire one asyncio lock, derive ball from previous state, insert it with seq = last + 1, and score predictions if needed in one transaction.
2. Commit. Queue the ball to all current connections while still holding the lock; separate sender tasks handle slow networks. Clients have bounded queues and are disconnected on overflow.
3. WebSocket connection supplies last-seen seq. Under the same lock capture the sequence high-water mark and subscribe. Release lock. Sender streams replay in 256-event keyset pages, then its live queue. Browser opt-in snapshot mode replaces long replay with up to 60 recent balls and one exact recap boundary; standard clients still receive all missed balls. Browser ignores duplicate seq and reconnects when a gap is detected.
4. AI commentary is scheduled after the live broadcast, not awaited. It may arrive late tagged with its original seq. The initial template is always factual and persisted. Background model calls require connected viewers and a wicket, six or completed over/innings. A durable quota ledger reserves separate daily and minute allowances for commentary, moderation, Q&A, insight explanations and admin probes. A 429 applies a retry-after cooldown. Ordinary balls keep immediate event-derived narration; anonymous consumers do not initiate model requests.

## Prediction race
Current next eligible target is determined from the authoritative last ball, not client clock. Server checks target and writes unique prediction inside the same lock used by simulator. Winner scoring occurs on over completion in the ball's transaction. Duplicate submissions get HTTP 409; first delivery locks that over.

## AI guardrails
Commentary: model sees only the event plus vetted factual phrasings. It must choose one exactly; otherwise a template is used. The model cannot introduce numbers or invented names. Ask: SQL event log is aggregated with pure Python, then the LLM can select one available fact key; only computed answer text is displayed. The app refuses out-of-scope data and uses a validated typed query plan for natural language paraphrases, then computes player totals, conceded runs, chase rate and other facts directly from persisted balls. Chat: obvious abuse is blocked by a local filter, optional LLM classifier returns ALLOW/BLOCK, malformed provider output falls back to rules. This is not a perfect multilingual abuse filter; extend with labeled adversarial tests before production.

## Why this design
- Single Python process with Neon PostgreSQL in production and SQLite WAL for local/test mode keeps commits/replay simple. A persistent database is essential for ephemeral hosting. Auth hashing is offloaded to a worker thread.
- PostgreSQL persists hosted state, but one process handles all fan-out. SQLite is the local/test default. At 100k viewers, socket memory, bandwidth and replay queries become bottlenecks first. Multiprocess deployment requires a DB that supports distributed writes, a single authoritative simulator, and Redis/pub-sub (or durable stream) for each WebSocket gateway. Use snapshot + high-watermark, stream replay batches, and partition by match. Do not merely start more workers: each would run a simulator and keep isolated subscriptions.
- One delivery every 2.5 seconds = about 35k rows/day if continuously viewed; without WebSocket viewers or recent REST readers the simulator pauses after its 10/15-second observation windows, reducing write/compute use; retention and archival need planning. REST history streams the required full JSON in pages; the UI opts into bounded snapshots for old cursors. At distributed scale, archive events and precompute aggregates.
- LLM timeout/fallback isolates provider delays and cost. Actual providers can enforce rate/usage caps. Public Groq moderation, typed Q&A and commentary calls have succeeded. Quota monitoring remains essential; separate per-ball LLM inference is not possible under the conservative free limit.
- Browser gets no key; only server-side env secret. Signup ignores client-supplied role. Password hash and session token never returned together. Add production HTTPS, CSP, stricter rate limits for auth/ask, and token rotation/logging as next improvements.

## Evidence features
- **Momentum:** roll up to the latest six legal balls of the current innings. Stabilized RPO = 6 × window runs / max(3, legal balls). Index = clamp(50 + 5 × (stabilized RPO − 6) − 13 × window wickets, 0, 100). 50 neutral, 65+ batting surge, 35 or less bowling pressure. The chart shows the latest 30 deliveries; swings of at least 10 points are ranked by absolute change. Every value has an as-of sequence. This is a transparent custom heuristic, not trained or calibrated probability of winning.
- **Missed recap:** the opt-in sync marker is generated from the replay snapshot captured with the subscription lock, sent after replay and before queuing live messages. The browser asks for (fromSeq, throughSeq], which the server queries using the sequenced primary key. Highlight events (wicket, six, innings end) and total counts are calculated only from that interval. Replaying historical data or switching to the last-12 demo uses the same function.
- **Prediction coach:** build a sample from completed overs only (up to 120), conditioning on opening/middle/late over phase when at least eight matching samples exist, rejecting the current incomplete over. For three buckets, P(bucket) = (count + 1)/(sample size + 3), a descriptive smoothed frequency. A logged-in user sees their own latest 40 scored calls via server-authenticated filtering. Directional bias compares the guessed bucket ordering to the actual total runs. Personalized advice is intentionally based on observed errors, not invented history.
- **AI insights:** on demand, the same API adapter offers the model evidence-backed statements and accepts only exact valid output; this prevents invented values and keeps model timeout away from simulator/WS. The default chart and coach do not depend on model availability. Labels distinguish LLM selection and deterministic fallback. The model never reads another fan's prediction history.
- **Scale:** the chart is refreshed from a small current-innings projection. Coach reads bounded recent innings only; recap can cover a long disconnection. For long-lived public traffic, push shared aggregate snapshots from the server, precompute completed-over buckets and use streaming/paginated replay.

## Quota planning
The free-plan default is conservative: 8/minute and 90 per rolling day, across reserved purpose budgets. The ledger reserves estimated input plus maximum output tokens before calling the provider. It counts attempts (not only successes), survives restart, and avoids draining interactive moderation and planning with background commentary. For real deployment verify the organization's limits and use a dedicated key/project with a spend cap. Provider status is visible as aggregate counters only.

## Storage recovery and free-host operating behavior

- PostgreSQL reconnects stale sessions and retries at most one safe read outside a transaction. A failed write or ambiguous commit is not replayed. Transaction rollback never reconnects mid-transaction; the next operation starts with a clean connection and reads the persisted sequence.
- A simulator storage failure closes live queues (1013); clients reconnect using last-seen sequence and recover ordered committed events. HTTP storage failures return 503; readiness checks the database rather than returning a constant OK.
- The simulator does not write when neither a WebSocket viewer nor a REST match reader is present after a short configurable observation grace, and does not emit catch-up fictional deliveries for time spent idle. Render may sleep; host probes and users can still activate Neon compute. No artificial keep-alive is needed. Health and storage probes do not renew the observation lease. Idle pause is an explicit free-host trade-off versus literal unobserved continuous match simulation.
- Commentary attempts are spaced at least 30 minutes apart in-process and limited to two per rolling hour by the durable ledger. The 90/day global cap, category allocations and minute/token caps remain enforced. Provider failure or unavailable quota storage falls back to data-derived narration.

## What-if Ball Lab (read-only counterfactual)
The user chooses a recorded legal event by immutable sequence number and an alternative legal event. The server reads only the selected innings prefix, calculates the actual and replacement snapshots using the same score and momentum functions, and compares chase state using the stored target. No new ball is generated, no later delivery is replayed, no prediction/timeline/leaderboard is changed, and no LLM tokens are consumed. Reject wides/no-balls, missing sequences and invalid outcome codes. This makes counterfactual reasoning inspectable rather than treating a fictional match as a real-world forecast.
