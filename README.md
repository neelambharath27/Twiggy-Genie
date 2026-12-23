Twiggy Genie
Food, figured out. An MCP-first food ordering prototype for the India AI Open build challenge. The supplied catalogue is preserved with its original IDs (120 restaurants, 3,000 dishes, six cities). All checkout paths share one commerce service and the same safety checks.
Live deployment
- Application: https://twiggy-genie-oxw6.onrender.com
- Public source: https://github.com/neelambharath27/Twiggy-Genie
- Remote MCP endpoint: https://twiggy-genie-oxw6.onrender.com/mcp
- Health check: https://twiggy-genie-oxw6.onrender.com/api/health
- API documentation: https://twiggy-genie-oxw6.onrender.com/docs
The deployed health endpoint returned 120 restaurants and 3,000 dishes. This is a simulated commerce prototype, not a real food delivery or payment service.
Architecture
React + TypeScript web client → FastAPI commerce service → PostgreSQL (Neon).
The Genie agent and official Python MCP SDK Streamable HTTP endpoint share commerce tools and deterministic validation. Groq assists with intent parsing; a local parser provides a fallback. One user owns each cart and order. See [ARCHITECTURE.md](ARCHITECTURE.md) for design details.
Quick start — Windows / VS Code
Prerequisites: Python 3.12, Node.js 22 (or 20.19+), Git. Clone the public repository or extract the project ZIP and open the inner Twiggy-Genie folder containing requirements.txt in VS Code.

Terminal 1 (PowerShell, repository root):
py -3.12 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env # First setup only; do not overwrite an existing .env
python -m uvicorn backend.main:app --reload --env-file .env --port 8000
Terminal 2:
cd frontend
npm ci
npm run dev
Open http://localhost:5173. Use the demo profile or sign up. The API documentation is at http://localhost:8000/docs. The demo uses an SQLite file, no paid model or database needed.

To run the single-service production build locally:
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn backend.main:app --env-file .env --host 0.0.0.0 --port 8000
Open http://localhost:8000. When using the original ZIP, prebuilt assets may already be included; otherwise build the frontend first.
PostgreSQL (recommended for deployment)
Set DATABASE_URL=postgresql://USER:PASSWORD@HOST/DB?sslmode=require in .env. Tables initialize at startup. Catalogue remains immutable JSON; users, hashed sessions, cart aggregates, and order snapshots are durable. Alternatively, start Docker Desktop and run docker compose up --build. Open http://localhost:8000.
PostgreSQL support uses psycopg transactions and row locks. Local Neon connectivity (SELECT 1) and database initialization succeeded; the deployed commerce workflow was also verified.
Optional model provider
Set LLM_API_KEY, LLM_BASE_URL and LLM_MODEL in .env. The OpenAI-compatible chat completion uses a typed function call to extract explicit search constraints. The local parser works without credentials and applies deterministic constraints first; no model is authorized to place orders. Any provider error falls back locally. Groq intent parsing was tested successfully (HTTP 200). Provider billing was not measured. The app is functional without an LLM key.
MCP connection (required contract)
Remote Streamable HTTP: https://twiggy-genie-oxw6.onrender.com/mcp (local: http://localhost:8000/mcp).
Get a fresh test user per test:
$body = @{diet="veg";allergens=@("peanut");city="Bengaluru";budget=500} | ConvertTo-Json
$token = (Invoke-RestMethod -Method Post -Uri https://twiggy-genie-oxw6.onrender.com/api/eval/token -ContentType application/json -Body $body).token
$token | Set-Clipboard
Use Authorization: Bearer <token> for every MCP request. Keep the token private; expires after seven days. For MCP Inspector, run npx @modelcontextprotocol/inspector, select Streamable HTTP, URL above, configure bearer token in headers/auth settings, connect, list tools and call them. The included integration test uses the official Python SDK's real Streamable HTTP client, not a mock. MCP Inspector browser connection and discovery of 10 tools were verified, and the Inspector CLI successfully executed search, cart, preview, placement and tracking. The older Inspector v0.15.0 browser form produced malformed arguments for some optional fields; using the CLI avoided that issue. Claude and Cursor were not independently tested.

Example remote CLI test (use a Node.js version supported by the installed Inspector; the test run succeeded with compatibility warnings on Node 20):
npx -y @modelcontextprotocol/inspector@latest --cli "https://twiggy-genie-oxw6.onrender.com/mcp" --transport http --header "Authorization: Bearer $token" --method tools/call --tool-name search_restaurants --tool-arg "city=Hyderabad" --tool-arg "diet=veg" --tool-arg "max_price=300" --tool-arg "limit=5"
Tools:
Tool	Input	Output
search_restaurants	query, cuisine, city, veg, diet, max_price, min_rating, max_eta (or max_eta_minutes), exclude_allergens, spice_level, limit, restaurant_id (all optional)	restaurants + matching dishes
get_menu	restaurant_id	restaurant + profile-compatible dishes
add_to_cart	dish_id, quantity=1	validated cart
view_cart	none	cart and total
update_cart	dish_id, quantity (0 removes), replace_id optional	atomically edited cart
clear_cart	none	empty cart
preview_order	high_value_confirmed=false	total, address, expiration, confirmation ID
place_order	confirmation_id	order snapshot
track_order	order_id	user's current order stage
cancel_order	order_id	cancelled order (before preparing)
Example: search (max_price:300, max_eta:30, diet:"veg", exclude_allergens:["peanut"]); choose a returned ID; call get_menu; add_to_cart; view_cart; preview_order; show preview to human, then after a clear yes call place_order with returned ID. For total > ₹2,000, show the first high-value preview and ask for explicit additional approval, call preview_order(high_value_confirmed:true), show the new preview, then ask for final approval. Never expose confirmation IDs in a public log. The server enforces the two-preview sequence but a remote assistant must truthfully represent human consent.
API
- POST /api/auth/signup and /api/auth/login; GET/PUT /api/profile
- POST /api/eval/token (evaluation contract, configurable)
- GET /api/restaurants and /api/restaurants/{restaurant_id}/menu
- GET /api/cart, GET /api/orders
- POST /api/tools/{name} with {"arguments": {...}} (SDK schema validated)
- POST /api/chat with {"message":"..."}; POST /api/chat/stream (SSE)
- GET /api/orders/{order_id}/stream (bearer-authenticated SSE)
- GET /api/health
Safety boundaries
- Allergen metadata normalized; explicit known dish names add conservative ingredient checks. Real kitchens can have cross-contact; an educational dataset cannot establish medical safety.
- Profile diet, allergens, city, total budget and restaurant open flag enforced on mutation, preview and placement; no unsafe fallback or automatic budget increase.
- Raw restaurant descriptions permanently excluded from agent/tool results; instruction text cannot change addresses.
- Confirmation ID random, user-specific, five-minute expiry, single use, bound to cart and profile fingerprint; mutations invalidate. High-value preview requires extra step when budget permits. Chat requires exact affirmative response and does not accept “order now” as a bypass.
- ETA uses haversine distance × 2.4 minutes/km + 3-minute dispatch + preparation. Address coordinates are optional; the demo uses city-centre coordinates, not live geocoding. Dataset is_open is authoritative. Status simulator derives state from elapsed wall clock, 12 sec per stage by default (demo, not real delivery). Multi-restaurant carts supported; total is item prices, no delivery fees/tax in dataset.
- Profile updates clear cart/preview, token hashes stored instead of raw tokens, salted 600k PBKDF2 password hashes.
- The public eval endpoint intentionally creates unrestricted fresh demo accounts, so use quotas/rate limits at an ingress for real public use. No payment, address geocoder or real food fulfillment.
Reproduce tests
From root with venv active, stop any service using port 8765 first:
python -X utf8 -m tests.integration
Then start backend (port 8000, no LLM key) and run:
python -X utf8 evals/run_evals.py --base-url http://127.0.0.1:8000
Evaluator uses fresh accounts and the actual HTTP chat API for every supplied intent; checks cart constraints, confirmation before ordering, and placement after yes. It is a conservative rubric; no external LLM judge. Results are written to evals/results.json (each run overwrites it). The local parser has $0 model cost; this excludes infrastructure costs. Live latency includes network, model and hosted service overhead. Integration proves SDK discovery and real calls, per-user isolation, budget/diet/allergen denial, lifecycle, confirmation, high-value flow, auth, multi-turn editing.
Actual measured results
Measured on December 23, 2026. All evaluation runs used the 40 supplied sample intents. These are observed results, not hidden-test scores.
Metric	Local deterministic	Live run 1	Live run 2	Live run 3 (latest reported)
Intents	40	40	40	40
Passed	35	32	32	34
Task success	87.5%	80%	80%	85%
Observed constraint violations	0	0	0	0
Average tool calls	3.25	2.95	2.95	3.15
Mean latency (ms)	78.38	2075.27	2136.26	2546.35
LLM cost (USD)	0	Not measured	Not measured	Not measured
The three live runs used LLM-assisted mode. Their results varied between 80% and 85%; the latest reported run is not a guaranteed success rate. The evaluation script writes the most recent run to [results.json](evals/results.json).
Reproduce the deployed evaluation
python -X utf8 evals/run_evals.py --base-url https://twiggy-genie-oxw6.onrender.com
Integration verification
- 13/13 local integration checks passed, including anonymous access rejection, SDK tool discovery, diet/allergen/budget/closed-restaurant checks, user isolation, prompt injection isolation, high-value confirmation, stale/expired/replayed confirmation rejection, signup/login, multi-turn chat edits, order simulation and early cancellation.
- Live health endpoint confirmed the full catalogue counts.
- Neon database connectivity and initialization verified; Groq intent parsing returned HTTP 200.
- Remote bearer authentication and all 10 tool definitions discovered in MCP Inspector.
- Live Inspector CLI search, add_to_cart, view_cart, preview_order, place_order and track_order verified.
- A ₹270 vegetarian demo order was placed with a valid preview confirmation and subsequently returned DELIVERED.
- Both a fabricated confirmation ID and a reused confirmation ID were rejected by the live server.
- On Windows, the integration test completed successfully after closing an open SQLite connection before temporary-directory cleanup; UTF-8 mode resolved the evaluation output encoding problem.
Failure analysis
The original local run failed intents 6, 15, 20, 29 and 34. The latest live run failed intents 6, 7, 15, 20, 29 and 34, all with a no-matching-cart-preview response. These are counted as failures, not concealed as passes.

Intent 6 references Spice House 7, absent from the catalogue (Spice House 64 and 94 exist). Intents 15 and 29 request chicken biryani for two in Delhi/Pune with no eligible open source listing for the exact request. Intents 20 and 34 had no eligible tree-nut-safe dessert candidate under ₹150 in the requested cities. Intent 7 additionally failed in the latest LLM-assisted run; its precise cause was not established. An earlier parsing issue where “that arrives in 30” accidentally became a restaurant search was fixed by requiring a word boundary before the from/at pattern. Intent 1 was then successful.
Deployment and maintenance
The repository is public and the application is deployed on Render using the included Dockerfile, with Neon PostgreSQL and Groq. The service builds the React frontend and serves it with FastAPI.

To reproduce deployment:
1. Connect the GitHub repository to a Render Web Service using the Docker runtime or included render.yaml blueprint.
2. Configure DATABASE_URL, LLM_API_KEY (optional), LLM_BASE_URL, LLM_MODEL and ENABLE_EVAL_TOKEN=true as appropriate in Render. Keep credentials in environment secrets, never Git.
3. Set the health check path to /api/health. Ensure the server uses the assigned PORT.
4. Verify the public application, health endpoint, fresh test token, authenticated MCP discovery and remote evaluation.
The challenge requires availability through January 31, 2027. Free hosting may sleep; use an appropriate hosting plan and monitor availability. Continued uptime has not been guaranteed. Keep the evaluation token endpoint enabled for the challenge and apply appropriate quotas/rate limiting before broader production use.

The current .env is ignored and was not tracked in the checked repository. This is not a complete historical secret audit; rotate any exposed credentials.
Limitations
- Latest live task success is 85% with six failures; LLM-assisted results vary between runs. Provider billing and hidden-test results are unmeasured.
- Allergen checks use catalogue metadata and conservative ingredient rules; they cannot guarantee real-world cross-contact safety.
- Delivery is simulated, geographic ETA is approximate and no real payment or fulfillment occurs.
- Group orders and weather recommendations are not implemented. Browser voice features depend on browser support; Hinglish support is limited.
- Remote MCP clients must truthfully obtain user consent before invoking place_order; a valid confirmation ID is necessary but does not independently prove human consent.
- Follow the competition's authorship and AI assistance rules; only make attestations that accurately describe your work.
Walkthrough
- Why confirmation lives in code: the model is not a trust boundary. A random single-use ID binds the exact cart/profile and expires. Transaction/row lock prevents replay and concurrent checkout.
- When ask vs act: if the request has enough safe constraints, search and preview; if no dish, missing item for quantity edit, allergy conflict, or cost ambiguity, clarify. Only exact yes after preview issues place_order.
- Eval failure: “Spice House 7” doesn't exist. We fail safely rather than redirect to an unrelated restaurant. The parser boundary bug was fixed and re-tested.
- Bonus: browser voice input/output (browser-dependent), limited Hinglish affirmation and search terms, past-order memory, live tracking, trace. Group links and weather suggestions not implemented.
See ARCHITECTURE.md for detailed design. The prototype is for simulated ordering only.
## Demo Access

No shared login credentials are required.

1. Open https://twiggy-genie-oxw6.onrender.com
2. Select Demo.
3. Configure the city, dietary preference, allergens,
   budget and delivery address.
4. Click Start Demo.
5. Enter a food ordering request in Genie Chat.

For automated MCP verification, obtain a fresh bearer
token using POST /api/eval/token.

## Feature Status

| Feature | Status |
|---|---|
| Authentication and user profiles | Implemented |
| Restaurant search and menu filters | Implemented |
| Cart management | Implemented |
| Authenticated remote MCP server | Implemented |
| All eight mandatory MCP tools | Implemented |
| Two additional cart tools | Implemented |
| AI-assisted natural-language ordering | Implemented |
| Multi-turn conversations | Implemented |
| Dietary and allergen guardrails | Implemented |
| Budget validation | Implemented |
| Secure order confirmation | Implemented |
| Prompt injection isolation | Implemented |
| Order status simulator | Implemented |
| Streaming chat and tool traces | Implemented |
| Preference memory | Implemented |
| Live order tracking | Implemented |
| Voice ordering | Browser-dependent |
| Hinglish support | Limited |
| Group ordering | Not implemented |
| Weather suggestions | Not implemented |

## AI Usage Log

| AI tool | Purpose |
|---|---|
| ChatGPT | Architecture and source code generation |
| ChatGPT | Frontend, backend and MCP implementation |
| ChatGPT | Debugging and testing assistance |
| ChatGPT | Documentation and deployment guidance |
| Groq | Runtime natural-language intent extraction |

The developer configured the Windows environment,
GitHub repository, Neon database, Groq API and Render
deployment, and executed local integration tests,
live evaluations and remote MCP verification.

The system uses deterministic backend guardrails
for safety-critical commerce operations rather than
relying solely on LLM instructions.

AI assistance was used during development.
Evaluation results and remaining limitations are
reported transparently.