# Krikbuzz Live
A mobile-first live cricket demo with a deterministic scoreboard, ordered WebSocket replay, prediction scoring, fan chat and data-grounded AI. The fictional teams and match are synthetic, not actual cricket data.

## Live demo

**[Open Krikbuzz Live](https://krikbuzz-live-a38o.onrender.com/)** — public Render Free deployment. If it is asleep, allow about a minute for the first load; once running, create a fan account to try predictions and chat. The simulator uses fictional cricket data.

- [Health](https://krikbuzz-live-a38o.onrender.com/api/health) · [Storage status](https://krikbuzz-live-a38o.onrender.com/api/storage/status) · [AI status](https://krikbuzz-live-a38o.onrender.com/api/ai/status)
- The public WebSocket scoreboard and persistent Neon PostgreSQL connection were checked on December 27. The standard local contract tests use SQLite; a separate real PostgreSQL recovery integration test covers disconnects and atomic rollback. Groq is configured on the public deployment; the AI status endpoint reported two successful real commentary requests and zero provider failures during the December 27 check. A public WebSocket disconnect/reconnect replay returned the next two sequences in order. A clearly labeled Release QA fan account completed signup, duplicate and invalid-login checks, scoring and leaderboard, real Groq moderation and a real typed query-planner answer, chat persistence, admin access rejection and logout/token revocation. The new live What-if lab compared recorded #2895 (19/1) with a hypothetical six (25/1), a +6 run and +30 momentum-point change without writing the event log.

## Start locally
Requires Python 3.12 (3.11 should also work), a terminal, and a modern browser.

```sh
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
# Windows: Copy-Item .env.example .env
python -m uvicorn app:app --host 0.0.0.0 --port 8000 --workers 1
```

Open http://localhost:8000. The simulator publishes a delivery every 2.5 seconds while a WebSocket viewer is present (plus a configurable 10-second reconnect grace), or while a REST reader polls the matches/balls endpoint (15-second observation lease). No observers means no background delivery writes after the grace ends; live deliveries resume on reconnect. Signup is free; create a fan in the UI. No fan or admin password is hardcoded in application code. The local admin email defaults to admin@example.test; set a strong ADMIN_PASSWORD in your local .env before first startup (the account is seeded once). Do not give judges administrator credentials unless requested; fan signup works. Test-only logins in test/contract.py (fan@example.test / fan-password and admin@example.test / admin-test-only) refer only to the temporary isolated test database; public judges can create a fresh fan account. No shared public administrator password is published.

## Configure real LLM mode
The application uses an OpenAI-compatible chat completions endpoint. Supply LLM_BASE_URL, LLM_MODEL and LLM_API_KEY via a local .env file or the host's secret manager. The default example targets Groq using openai/gpt-oss-20b. Status and aggregate provider results are available at /api/ai/status. Never commit an API key. Without one the app **explicitly runs in deterministic fallback mode**; the live simulator and grounded stats still work, but LLM-specific requirements are not fully verified until a provider key is configured. A provider outage or timeout falls back to a factual template, conservative rules, or stored-data retrieval.

## Deploy
The public deployment uses Render Free with a dedicated Neon PostgreSQL database (configured via DATABASE_URL). A Dockerfile and Railway config are also included for alternative deployment. Host requirements:
- One instance / one Uvicorn worker (the WebSocket hub is single-process).
- For PostgreSQL, set DATABASE_URL as a secret. Alternatively set DATABASE_PATH=/data/krikbuzz.sqlite3 and mount a persistent volume at /data; otherwise SQLite data may be lost on restart or redeploy.
- Configure LLM credentials and a random ADMIN_PASSWORD as secrets.
- Ensure PORT is provided by the host. Deploy, generate an HTTPS domain, verify /api/health and WSS from an unauthenticated/incognito browser.
- Keep the demo reachable through 31 January. Free Render may cold-start; do not use a keep-awake ping. Simulator pauses after both the WebSocket and REST observation leases expire. This is a deliberate free-host trade-off: an unobserved match does not advance while idle; observed match endpoints and WebSocket sessions remain live. Host health checks and real visitors can still wake the database; free quota remains an operational limit.

Docker locally: `docker compose up --build` with .env created first.

## API contract
All routes are relative to the deployment URL. The match id is demo.

| Method | Path | Contract |
|---|---|---|
| GET | /api/health | {"status":"ok"} |
| POST | /api/auth/signup | email,password,name -> token,user |
| POST | /api/auth/login | email,password -> token,user |
| GET | /api/matches | matches array with scoreboard and nextPrediction |
| GET | /api/matches/demo/balls?since=0 | {balls:[...]} strictly after seq |
| WS | /ws?matchId=demo&since=0 | each ball has type=ball and strictly increasing seq; replay first |
| POST | /api/matches/demo/predictions | Bearer token; innings,over,bucket (0-5,6-10,11+) |
| GET | /api/matches/demo/leaderboard | {leaderboard:[...]} |
| POST | /api/matches/demo/chat | Bearer token; text -> message; 422 abuse, 429 rate |
| POST | /api/matches/demo/ask | question -> answer, source, asOfSeq |
| POST | /api/matches/demo/simulate | admin Bearer only |

Additional self-service routes: GET /api/auth/me, GET /api/matches/demo/predictions/me, GET /api/matches/demo/chat. WebSocket other event types: commentary (by seq), chat, leaderboard. The simulator stores a ball prior to broadcasting; post-delivery commentary updates do not advance the sequence. For simplicity innings IDs are monotonic across demo matches, overs are one-based and each innings contains up to five overs; the second innings ends on a successful chase. Prediction target is the next not-started over, exposed by the matches API and UI. Points are assigned atomically on over completion: 10 exact / 3 adjacent / 0 otherwise.

## Requirements map (local results, not deployment claims)
- M1: signup/login, salted scrypt passwords, expiring opaque bearer-token hash, role gates, server-created fan role; contract tested.
- M2: SQLite or PostgreSQL event log; legal deliveries update overs; wides/no-balls are extras without legal-ball increment; derived runs/wickets/run rate; unit tested.
- M3: WebSocket snapshot/replay boundary atomic with subscription, FIFO fan-out; 50 local clients tested and missed balls replayed in sequence. The public-link 50-client bounded fan-out audit on December 27 observed two common live deliveries (#2901 and #2902): 50/50 each, zero errors, receive spreads 74.0 ms and 57.9 ms; server timestamp to latest client receipt 233.1 ms and 201.6 ms (clock-skew-sensitive). Local and CI tests also passed.
- M4: prediction uniqueness, next-over eligibility and transaction scoring; contract tested.
- M5: real-time fan chat, 5 attempts/10 seconds incl. blocked attempts, basic rule filter and optional LLM moderation; rate and blocking tested locally. Real Groq ALLOW on the labeled Release QA message was verified on the public deployment, along with HTTP 422 rule rejection; fallback is less comprehensive.
- M6: commentary is immediate data-only fallback, provider-selected factual phrasing in background while viewers are connected; typed Q&A plans are validated and executed over stored events. Local fallback tested. Real Groq commentary, authenticated typed query planning and moderation were verified on the hosted deployment. Every ball has immediate factual templated narration, but the rate-limited free plan does not run a separate LLM call for every ball; this is a partial interpretation of literal M6.
- M7: responsive HTML/CSS layout, labels, keyboard focus, empty/loading/error states, connection status. HTTP and JS syntax tested; browser smoke script covers mobile and desktop viewport behavior.
- Bonus: install manifest and service worker cache shell plus last scoreboard localStorage. Offline reload passed in Playwright: cached scorecard and sequence were preserved after enabling offline mode. No push notifications, voice input or multi-instance Redis support implemented.

## Test
```sh
python -m unittest discover -s test -v
python test/contract.py
```
The contract test uses isolated SQLite storage and an admin-triggered simulator. It checks API behavior, a 50-client WebSocket fan-out, exact replay, prediction and moderation failures, chat rate limiting and grounded answers. It reports real elapsed local latency. It does not test provider calls without a key.

## AI usage
ChatGPT (Jarvis) assisted with architecture, implementation, automated tests, documentation, and review-driven fixes. Reproducible test commands and the independently reviewable source are included; the results below are assistant-run tests. Public-link, PostgreSQL connectivity, reconnect and real Groq commentary checks passed on December 27. The source is designed for inspection through the event log, typed query plans, and reproducible tests.

## Match intelligence
- **Momentum radar:** transparent current-innings pressure score, chart and turning-point evidence.
- **Missed match recap:** exact cursor range, aggregated runs/wickets/boundaries and highlighted deliveries. For long reconnects the browser explicitly requests a bounded snapshot while the standard API and WebSocket contracts still stream every missed ball.
- **What-if Ball Lab:** replace one recorded legal delivery with a hypothetical dot, boundary or wicket and compare the exact score, momentum, and chase pressure at that sequence. The stored event log is never modified, future balls are not replayed, no win probability is invented, and no LLM requests are spent.
- **Prediction coach:** historical distribution, conditioned on over phase if enough samples exist; personalized error direction and exact accuracy. This is a synthetic-match learning aid, not a reliable real-world predictor.

## Regression results
- Unit suite, integration contract suite, and separate day-long reconnect simulation passed locally. A separate PostgreSQL 16 regression terminated a live database backend, verified transaction rollback and recovery, and confirmed health, leaderboard, matches, and the WebSocket stream recovered. A full local database shutdown returned HTTP 503 for health and matches; after restart both recovered without an application restart.
- 50 clients received the same delivery sequence in the integration test.
- 34,560-delivery backlog: 2 browser WebSocket frames totaling 29,490 bytes; exact recap retained. Raw API/WS still delivered 300 ordered balls across a keyset page boundary.
- Regressions cover sports metaphors, obfuscated profanity, named-player runs, required chase rate, most-expensive bowler, out-of-scope IPL history, and untrusted model plans.
- Python and JavaScript syntax checks and automated tests passed; a repository-wide Black/Prettier conformance gate has not been enforced.

### Additional endpoints
- GET /api/ai/status: model configuration and aggregate success/failure counters (no secrets).
- GET /api/matches/demo/momentum?explain=true
- GET /api/matches/demo/what-if?seq=123&outcome=6: read-only comparison at one recorded legal ball
- GET /api/matches/demo/recap?since=10&until=20&explain=true
- GET /api/matches/demo/prediction-coach
- WS /ws?matchId=demo&since=0&sync=true&maxReplay=120: opt-in browser snapshot mode.
- python test/replay_day.py: 24-hour-sized replay regression.

Provider defaults use Groq's documented replacement openai/gpt-oss-20b, low reasoning effort and 512 completion tokens. Provider model requests are reserved: up to 90 per rolling 24 hours (30 commentary, 28 moderation, 20 Q&A, 7 optional explanations, 5 administrator connectivity probes) and 8 per minute overall, with separate minute caps and conservative token reservations. The quota ledger uses the primary configured database and survives restarts on persistent storage. Only major delivery events with viewers can request LLM commentary. Attempts are spaced 30 minutes apart in-process, with a persistent rolling cap of two per hour; ordinary balls always receive deterministic live narration. Anonymous Q&A uses only deterministic queries; signed-in Q&A can use a cached, validated plan. See `/api/ai/status` and admin-only `POST /api/ai/probe`. The provider request path is tested using a mock response; actual provider use requires configuration. See https://console.groq.com/docs/deprecations and https://console.groq.com/docs/model/openai/gpt-oss-20b.


## Final hardening
- Mobile navigation stays accessible at the top with direct Live, Predictions and Chat jumps.
- Fallback moderation blocks additional explicit harm wishes, targeted Hindi insults and standalone/targeted abusive abbreviations, but permits ordinary contextual `bc` and `MC Stan`. It is not an exhaustive multilingual classifier.
- Login rate remains limited per client IP; the tighter eight-attempt limit is scoped to the IP/email pair and clears on successful authentication, preventing one distinct IP from globally locking an email. The deployment's reverse-proxy IP forwarding has not been independently verified; users sharing a true or proxied IP can still share IP limits.
- Q&A fails closed for unknown entities and unsupported team/player filters (including player totals by over). Exact named-team score queries are answered only when that team is the batting side in the stored innings; opponent/unknown team requests and unnamed-batter strike rates refuse. Exact basic snapshot questions include current batter pair (reusing the simulator's strike rotation), total extras, a specified over's runs, code-mixed score and current chase/match result without predicting a winner. Its conservative vocabulary can refuse valid unfamiliar phrasing; this is deliberate instead of returning a confidently unrelated total. The model can still plan supported team-level paraphrases; exact known-player queries remain deterministic.
- A fresh real Groq-selected commentary was observed on delivery #3805 at the 16:24 IST recheck, in addition to prior live moderation and Q&A proof. This confirms live provider use, not per-ball model inference.

## Security and CI
- Signup/login and Q&A have process-local throttles; login uses a global IP cap plus a tighter IP/email pair cap. Logout revokes the bearer token; the browser clears its session; CSP and related security headers protect app pages. Anonymous match stats remain accessible.
- Exact top-level dependency versions are pinned. The CI workflow runs unit, API, reconnect and mobile/desktop browser smoke tests. Run `pip install -r requirements-test.txt`, `python -m playwright install chromium`, then `python test/browser_smoke.py`.
- Match retention remains an operational consideration: archive immutable match event ranges to object storage with sequence-range indexing before pruning; do not silently delete a range needed by replay contract tests.

The earlier [extended CI run](https://github.com/CreatorguyS/krikbuzz-live/actions/runs/52093493775) passed its then-current 22 unit tests, API/replay, mobile and desktop browser checks (including What-if Lab), offline PWA reload, and the real PostgreSQL recovery job. The current suite has additional guardrail, auth, named-team and deterministic basic-question regressions (27 tests). Local browser execution is environment-dependent. The public repository history was also scanned for common API-key/credential patterns across 77 reachable Git blobs; no potential matches were found (not an exhaustive secrets guarantee).

### Optional PostgreSQL durable deployment
Set `DATABASE_URL` to a dedicated PostgreSQL database connection string as an environment secret when deploying on ephemeral free hosts. Match events, accounts, token hashes, predictions, chat, and the LLM quota ledger use that database; no connection string belongs in Git. SQLite remains the local/test default. `GET /api/storage/status` shows the backend and last sequence without exposing the URL. A free web instance may still sleep; durable storage preserves events across its restarts. The public deployment's storage status endpoint confirmed PostgreSQL on December 27. The storage adapter reconnects stale sessions, retries one read outside transactions, and never blindly replays writes or commits. If a transaction loses its connection, clients reconnect/replay from their last sequence; failed storage health returns HTTP 503. The isolated PostgreSQL test targets localhost only and checks recovery:
```sh
PG_TEST_URL=postgresql://postgres:postgres@127.0.0.1:5432/krikbuzz_recovery_test python test/postgres_recovery.py
```
Use a dedicated local test database, never the public database.
