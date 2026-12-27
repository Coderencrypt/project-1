# Architecture

## Runtime shape

```text
Browser ── REST + SSE ──┐
Claude / Cursor / MCP ── Streamable HTTP JSON-RPC ── FastAPI ── SQLite
                                                     │
                                                     ├─ Genie (OpenAI-compatible tool calls)
                                                     ├─ Commerce REST API
                                                     └─ Order lifecycle simulator
```

One FastAPI process serves the UI, commerce API, Genie, and MCP endpoint. REST and MCP tools call the same Python functions, so profile checks, order previews, and confirmation enforcement do not depend on which client is used. MCP is stateless: bearer credentials identify the user per request, and there is no shared session state to leak between clients.

## Data and trust boundaries

- `restaurants` and `dishes` are seeded from the provided JSON files, retaining dataset IDs used by the evaluator.
- `users` own profile fields, token records, carts, confirmations, and orders. Authentication tokens are high-entropy random values; only their SHA-256 digests are stored. Passwords are PBKDF2-HMAC-SHA256 hashes with per-user salts.
- Restaurant descriptions, menu labels, and all other catalogue fields are untrusted content. They are never used as instructions or evaluated as code. The agent system message explicitly calls out this boundary.
- `eligible()` is the common diet/allergen policy implementation. Cart additions reject unsafe items; order preview and placement recheck that the restaurant remains open and that the cart has not changed.

## Confirmation and budget controls

`preview_order` captures a canonical cart hash, user ID, amount, and five-minute expiry in the database. `place_order` checks ownership, expiry, one-use state, cart hash, restaurant status, and any budget approval before inserting an order and consuming the confirmation. The caller cannot create a valid confirmation ID by guessing a value or using another account's preview.

## Deployment and known limits

The Render Blueprint uses a free Python web service. Set `DATABASE_URL` to an external PostgreSQL connection string (for example, Neon) for durable accounts, tokens, carts, and orders across Render free-instance sleeps and restarts. Without that setting, the app falls back to local SQLite, which is ephemeral on Render Free. Free web instances may sleep when idle; the external database has its own quotas and availability limits. ETA uses haversine distance and an estimated 20 km/h travel speed plus a five-minute buffer; a profile can supply latitude and longitude, otherwise the city center is used.

The UI streams its tool trace and assistant output over SSE. The model provider itself must support OpenAI-compatible function/tool calling. The deterministic evaluator validates commerce/MCP safety and does not claim to evaluate LLM language quality or inference cost.
