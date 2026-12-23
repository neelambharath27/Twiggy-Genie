# Twiggy Genie architecture

```mermaid
flowchart TD
  A[External MCP client] -->|Bearer + Streamable HTTP /mcp| M[Official FastMCP SDK]
  B[React TypeScript browser] -->|Bearer HTTP + SSE| F[FastAPI]
  F --> G[Genie intent parser]
  L[Optional LLM function-call extraction] --> G
  G --> T[Shared typed tool functions]
  M --> T
  F --> T
  T --> C[Commerce transactional safety checks]
  C --> D[(Immutable JSON catalogue)]
  C --> U[(PostgreSQL or local SQLite)]
  U --> S[Timestamp-based order simulation]
  S --> F
```

## Modules
- backend/store.py: Profile validation, token issuance and lookup, PBKDF2 hash, database connection and transactional lock. Database schema: users (id, unique email, password hash, profile JSON, state JSON), sessions (token digest, user FK, expiry). Aggregate state holds cart map (dish ID→quantity), confirmation metadata, immutable order snapshots, minimal chat preferences; no global mutable shared carts. SQLite uses BEGIN IMMEDIATE; PostgreSQL SELECT FOR UPDATE serializes mutations across workers. The aggregate design favors simple atomic semantics over a full normalized cart/order table; production should split tables and index order history.
- backend/commerce.py: loads both catalogue files at startup, deterministic filters, ETA calculation, validation, cart state, confirmation lifecycle, order tracking and cancellation. Prices are integer INR. No catalogue descriptions enter the tools.
- backend/mcp_server.py: official SDK, bearer middleware binds request-local UID with ContextVar, structured tool results defined in schemas.py. MCP stateless HTTP mode avoids unauthenticated sessions and every request verifies token. SDK serves /mcp directly through the FastAPI router.
- backend/agent.py: conservative rule/intent parser optionally augmented with model function extraction. Shared tool calls run in user context. Trace callbacks stream tool completion; text is streamed as chunks. Explicit affirmative gate; no LLM order execution. Pending preview id stays server-side; direct manual cart changes invalidate it.
- backend/main.py: APIs, static production frontend, live SSE trace/reply and order status.
- frontend: React TS, Tailwind, responsive chat, menu discovery, live cart, auth/profile, browser speech, order history/status updates. API token is localStorage for demo usability; production should consider HttpOnly secure cookie for web auth and separate MCP tokens.
- evals and tests: 40 intent HTTP runs plus a real SDK client integration suite.

## Checkout sequence
```mermaid
sequenceDiagram
    participant U as Human
    participant G as Genie or MCP client
    participant C as Commerce service
    U->>G: Request with constraints
    G->>C: search_restaurants / get_menu
    G->>C: add_to_cart
    C->>C: Check diet, allergens, city, open state, total
    G->>C: preview_order
    C-->>G: Cart snapshot, token, expiration
    G-->>U: Show price, ETA and address
    U->>G: Yes (high value: two separate approvals)
    G->>C: place_order(confirmation_id)
    C->>C: Lock user, validate fingerprint/expiry/safety, consume id
    C-->>G: PLACED order id
    G-->>U: Confirmation and tracking
```

## Threat model and tradeoffs
Untrusted data = raw catalogue descriptions, any external LLM output and client arguments. Exclude descriptions instead of hoping the model ignores them, and enforce invariants at the write layer. No raw profile data is sent to the model; only current chat text is sent if the optional key is configured. Direct remote clients can invoke preview and claim human consent; protocol cannot prove human interaction, so code can prove only valid preview, expiration and high-value sequence. Genie itself waits for an explicit yes. No cross-user resource access; no caller-supplied user id.
Dataset has artificial descriptions and inaccurate availability compared to real restaurants; do not present this as actual food availability. PostgreSQL and LLM provider paths require deployed verification. No production rate limits or multi-factor auth. Orders, tracking, and payments are simulations. The app is a hackathon prototype, not a production ordering system.
