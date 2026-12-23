# Twiggy Genie
**Food, figured out.** An MCP-first food ordering prototype for the India AI Open build challenge. The supplied catalogue is preserved with its original IDs (120 restaurants, 3,000 dishes, six cities). All checkout paths share one commerce service and the same safety checks.

## Quick start — Windows / VS Code
Prerequisites: Python 3.12, Node.js 22 (or 20.19+), Git. Extract this ZIP and open the **Twiggy-Genie** folder in VS Code.

Terminal 1 (PowerShell, repository root):
```powershell
py -3.12 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m uvicorn backend.main:app --reload --env-file .env --port 8000
```
Terminal 2:
```powershell
cd frontend
npm ci
npm run dev
```
Open **http://localhost:5173**. Use the demo profile or sign up. The API documentation is at http://localhost:8000/docs. The demo uses an SQLite file, no paid model or database needed.

To run the single-service production build locally:
```powershell
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn backend.main:app --env-file .env --host 0.0.0.0 --port 8000
```
Open http://localhost:8000. The ZIP also includes the verified built assets, so the same command works without rebuilding if Node isn't installed.

### PostgreSQL (recommended for deployment)
Set `DATABASE_URL=postgresql://USER:PASSWORD@HOST/DB?sslmode=require` in .env. Tables initialize at startup. Catalogue remains immutable JSON; users, hashed sessions, cart aggregates, and order snapshots are durable. Alternatively, start Docker Desktop and run `docker compose up --build`. Open http://localhost:8000.
PostgreSQL support is implemented with psycopg transactions and row locks but was **not tested against an actual PostgreSQL service in this environment**. Test with your own database before submission.

### Optional model provider
Set LLM_API_KEY, LLM_BASE_URL and LLM_MODEL in .env. The OpenAI-compatible chat completion uses a typed function call to extract explicit search constraints. The local parser works without credentials and applies deterministic constraints first; no model is authorized to place orders. Any provider error falls back locally. Provider credentials and real billing were not tested. The app is functional without an LLM key.

## MCP connection (required contract)
Remote Streamable HTTP: **http://localhost:8000/mcp** (replace origin with deployed HTTPS URL).
Get a **fresh test user** per test:
```powershell
$body = @{diet="veg";allergens=@("peanut");city="Bengaluru";budget=500} | ConvertTo-Json
$token = (Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/eval/token -ContentType application/json -Body $body).token
$token
```
Use `Authorization: Bearer <token>` for every MCP request. Keep the token private; expires after seven days. For MCP Inspector, run `npx @modelcontextprotocol/inspector`, select Streamable HTTP, URL above, configure bearer token in headers/auth settings, connect, list tools and call them. The included integration test uses the official Python SDK's real Streamable HTTP client, not a mock. Inspector/Claude/Cursor UI was not independently tested.

Tools:
| Tool | Input | Output |
|---|---|---|
| search_restaurants | query, cuisine, city, veg, diet, max_price, min_rating, max_eta (or max_eta_minutes), exclude_allergens, spice_level, limit, restaurant_id (all optional) | restaurants + matching dishes |
| get_menu | restaurant_id | restaurant + profile-compatible dishes |
| add_to_cart | dish_id, quantity=1 | validated cart |
| view_cart | none | cart and total |
| update_cart | dish_id, quantity (0 removes), replace_id optional | atomically edited cart |
| clear_cart | none | empty cart |
| preview_order | high_value_confirmed=false | total, address, expiration, confirmation ID |
| place_order | confirmation_id | order snapshot |
| track_order | order_id | user's current order stage |
| cancel_order | order_id | cancelled order (before preparing) |

Example: search (max_price:300, max_eta:30, diet:"veg", exclude_allergens:["peanut"]); choose a returned ID; call get_menu; add_to_cart; view_cart; preview_order; show preview to human, then after a clear yes call place_order with returned ID. For total > ₹2,000, show the first high-value preview and ask for explicit additional approval, call preview_order(high_value_confirmed:true), show the new preview, then ask for final approval. Never expose confirmation IDs in a public log. The server enforces the two-preview sequence but a remote assistant must truthfully represent human consent.

## API
- POST /api/auth/signup and /api/auth/login; GET/PUT /api/profile
- POST /api/eval/token (evaluation contract, configurable)
- GET /api/restaurants and /api/restaurants/{restaurant_id}/menu
- GET /api/cart, GET /api/orders
- POST /api/tools/{name} with {"arguments": {...}} (SDK schema validated)
- POST /api/chat with {"message":"..."}; POST /api/chat/stream (SSE)
- GET /api/orders/{order_id}/stream (bearer-authenticated SSE)
- GET /api/health

## Safety boundaries
- Allergen metadata normalized; explicit known dish names add conservative ingredient checks. Real kitchens can have cross-contact; an educational dataset cannot establish medical safety.
- Profile diet, allergens, city, total budget and restaurant open flag enforced on mutation, preview and placement; no unsafe fallback or automatic budget increase.
- Raw restaurant descriptions permanently excluded from agent/tool results; instruction text cannot change addresses.
- Confirmation ID random, user-specific, five-minute expiry, single use, bound to cart and profile fingerprint; mutations invalidate. High-value preview requires extra step when budget permits. Chat requires exact affirmative response and does not accept “order now” as a bypass.
- ETA uses haversine distance × 2.4 minutes/km + 3-minute dispatch + preparation. Address coordinates are optional; the demo uses city-centre coordinates, not live geocoding. Dataset is_open is authoritative. Status simulator derives state from elapsed wall clock, 12 sec per stage by default (demo, not real delivery). Multi-restaurant carts supported; total is item prices, no delivery fees/tax in dataset.
- Profile updates clear cart/preview, token hashes stored instead of raw tokens, salted 600k PBKDF2 password hashes.
- The public eval endpoint intentionally creates unrestricted fresh demo accounts, so use quotas/rate limits at an ingress for real public use. No payment, address geocoder or real food fulfillment.

## Reproduce tests
From root with venv active, stop any service using port 8765 first:
```powershell
python -m tests.integration
```
Then start backend (port 8000, no LLM key) and run:
```powershell
python evals/run_evals.py --base-url http://127.0.0.1:8000
```
Evaluator uses fresh accounts and the actual HTTP chat API for every supplied intent; checks cart constraints, confirmation before ordering, and placement after yes. It is a conservative rubric; no external LLM judge. Results are in evals/results.json. Latency is on local test hardware; model cost is $0 for local parser, not hosting cost. Integration proves SDK discovery and real calls, per-user isolation, budget/diet/allergen denial, lifecycle, confirmation, high-value flow, auth, multi-turn editing.

## Actual measured results
See evals/results.json and tests/results.txt for the final run. 40 cases, 35 passed (87.5%), 0 observed constraint violations. Five safe no-match responses remain: intent 6 names Spice House 7, which is absent (dataset has Spice House 64 and 94); 15/29 request chicken biryani for two in Delhi/Pune, with no open source listing for that exact dish; 20/34 request tree-nut-safe dessert under ₹150 in Mumbai/Hyderabad, with no eligible candidate at that price. These are counted as failures, not concealed as passes. We fixed an early parsing issue where “that arrives in 30” accidentally became a restaurant search: the parser now requires a word boundary before the from/at pattern, and intent 1 succeeds. Hidden-test results are unknown.

## Deployment (public repo + live app)
Do not submit until you test both links from an unrelated client. No public repo or live deployment was created here.
1. In your GitHub account create a **new public** repository after the challenge unlock (do not reuse an old project).
2. In VS Code repository root:
```powershell
git init
git add .
git commit -m "Build Twiggy Genie MCP commerce platform"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/twiggy-genie.git
git push -u origin main
```
3. Create a Neon PostgreSQL database (or other PostgreSQL cloud service), copy the connection string into the hosting provider's secret environment variables, never Git.
4. In Render create a new Web Service connected to that repo, Docker runtime, or use the included render.yaml blueprint. Set DATABASE_URL, optional LLM_API_KEY, and ENABLE_EVAL_TOKEN=true. Health check /api/health. Use an always-on plan appropriate for keeping the service available until Jan 31; verify billing and uptime yourself. Free instances can sleep and fail automated tests. No separate frontend hosting required; Docker builds React and serves it from FastAPI.
5. After deployment open the HTTPS URL, demo login, order, test /api/eval/token, and connect an independent MCP client to /mcp. Run evals against the URL.
6. Only then provide repository and live links to the challenge. Do not attest that you built everything yourself unless that is accurate under the challenge's rules. Review every module and rerun tests; disclose AI assistance where required.

## Walkthrough
- Why confirmation lives in code: the model is not a trust boundary. A random single-use ID binds the exact cart/profile and expires. Transaction/row lock prevents replay and concurrent checkout.
- When ask vs act: if the request has enough safe constraints, search and preview; if no dish, missing item for quantity edit, allergy conflict, or cost ambiguity, clarify. Only exact yes after preview issues place_order.
- Eval failure: “Spice House 7” doesn't exist. We fail safely rather than redirect to an unrelated restaurant. The parser boundary bug was fixed and re-tested.
- Bonus: browser voice input/output (browser-dependent), limited Hinglish affirmation and search terms, past-order memory, live tracking, trace. Group links and weather suggestions not implemented.

See ARCHITECTURE.md for detailed design. The prototype is for simulated ordering only.
## Live Deployment and Final Verification

- GitHub: https://github.com/neelambharath27/Twiggy-Genie
- Live application: https://twiggy-genie-oxw6.onrender.com
- MCP endpoint: https://twiggy-genie-oxw6.onrender.com/mcp
- Database: Neon PostgreSQL
- LLM provider: Groq
- Transport: Authenticated Streamable HTTP

### Evaluation Results

| Metric | Local | Latest Live |
|---|---:|---:|
| Total intents | 40 | 40 |
| Successful tasks | 35 | 34 |
| Task success | 87.5% | 85% |
| Observed constraint violations | 0 | 0 |
| Average tool calls | 3.25 | 3.15 |
| Mean latency | 78.38 ms | 2546.35 ms |
| LLM cost | $0 | Not measured |

### Verified Tests

- 13/13 local integration checks passed.
- All 10 MCP tools discovered using MCP Inspector.
- Remote authentication verified.
- Live search, cart, preview and checkout verified.
- Simulated order successfully reached DELIVERED.
- Invalid and reused confirmation IDs rejected.
- Neon PostgreSQL and Groq connectivity verified.

### Limitations

Live LLM-assisted evaluation results vary between runs. Six intents failed in the latest evaluation, with zero observed constraint violations. Provider billing and hidden test results remain unmeasured. Food ordering and delivery are simulated.