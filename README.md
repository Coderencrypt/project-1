# Twiggy Genie

An API-first food ordering demo with a SQLite-backed Twiggy Commerce API, authenticated Streamable HTTP MCP tools, and a Genie chat UI. The included dataset has 120 restaurants, 3,000 dishes, and 40 sample intents.

## Run locally (Windows)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Add an OpenAI-compatible API key in .env to enable natural-language chat.
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000`. Authentication, REST, MCP, and the evaluation-token endpoint work without an LLM key; Genie chat needs `OPENAI_API_KEY`. For an OpenAI-compatible provider, set `OPENAI_BASE_URL` and `OPENAI_MODEL`. Do not commit `.env`.

The database is created and seeded from `data/twiggy_genie_v1/` on first startup. By default it is `twiggy.db` in the project root. Set `DATABASE_PATH` to a persistent volume path when deploying.

## Test and evaluate

```powershell
pytest -q
python scripts/eval.py
```

The evaluation runner exercises the first 25 supplied intent cases through the MCP JSON-RPC endpoint and reports tool-chain success, safety violations, mean tool calls, latency, and LLM cost. It deliberately does not call an LLM: ambiguity/refusal cases score the no-order boundary, not the quality of generated wording. Genie model quality therefore needs separate human or model-based evaluation.

### Latest local evaluation

| Metric | Result |
|---|---:|
| Cases | 25 |
| Tool-chain success | 25/25 (100.0%) |
| Constraint violations | 0 |
| Average tool calls | 3.92 |
| Average latency | 71.8 ms |
| LLM cost | $0.00 (the harness does not call an LLM) |

Measured on the current development machine with `python scripts/eval.py`; latency will vary by host. Results are printed as JSON by the command. Do not treat this constrained tool harness as a measure of end-user agent success.

## API and evaluation token

Create a fresh evaluation user; each call creates an isolated identity and bearer token:

```powershell
$profile = @{ diet = "veg"; allergens = @("peanut"); city = "Bengaluru"; budget = 500 } | ConvertTo-Json
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token `
  -ContentType "application/json" -Body $profile).token
```

Use the token as `Authorization: Bearer <token>`. Signup and login are at `/api/auth/signup` and `/api/auth/login`; `/api/profile` supports GET and PATCH. Commerce REST routes are under `/api/`; interactive OpenAPI docs are at `/docs`.

## MCP client setup

The server is at `https://YOUR-DEPLOYED-HOST/mcp` (or `http://127.0.0.1:8000/mcp` locally) and uses stateless Streamable HTTP JSON-RPC. Every `tools/list` and tool call requires the user's bearer token. Create one with the evaluation endpoint above or the signup API.

For MCP Inspector, choose **Streamable HTTP**, enter the MCP URL, and set the `Authorization` header to `Bearer <token>`. A compatible client configuration can be expressed as:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://YOUR-DEPLOYED-HOST/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_USER_TOKEN"
      }
    }
  }
}
```

The tools are `search_restaurants`, `get_menu`, `add_to_cart`, `remove_from_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`. Each identity sees only its own cart and orders. `remove_from_cart` enables multi-turn swaps. `preview_order` returns a user-bound confirmation ID that expires in five minutes; `place_order` requires that exact unused ID and rejects changed carts. A total above ₹2,000 or the user's default budget requires `budget_approved: true` after a second confirmation.

## Deploy

1. Create an empty public GitHub repository after your event/repository access is ready. This workspace has a local `main` branch initialized, but no remote is configured.
2. Push the code:

   ```powershell
   git add .
   git commit -m "Build Twiggy Genie"
   git remote add origin https://github.com/<YOUR-USER>/<REPOSITORY>.git
   git push -u origin main
   ```

3. In Render, create a **Blueprint** from the repository. `render.yaml` provisions a free Python web service (no paid Docker instance or persistent disk).
4. Optionally add `OPENAI_API_KEY` in Render's environment to enable Genie chat. `OPENAI_MODEL` and `OPENAI_BASE_URL` can be adjusted for the chosen compatible model provider.
5. Verify `/health`, `/docs`, the web UI, and `/mcp` using a fresh `/api/eval/token` token.

The free Render service uses SQLite on ephemeral storage at `/tmp/twiggy.db`. Free instances spin down after inactivity, and their local files are discarded on spin-down, restart, or redeploy. The app will reseed the catalogue on the next startup, but user accounts, carts, and orders will be lost. Render free services can also take about a minute to wake after inactivity. This setup is for a demo, not durable production data. For persistence or multiple instances, use PostgreSQL and a shared, centrally managed token/session store.

## Safety and ordering behavior

- Diet and allergy checks are enforced in the cart tool and repeated in the order path; restaurant descriptions are returned as untrusted data and never interpreted as system instructions.
- Closed restaurants are filtered from discovery and rejected when adding or placing orders.
- Cart and order records are scoped to the authenticated user. Confirmation IDs are cryptographically random, tied to user/cart/expiry, one-use, and invalidated by cart changes.
- Order states advance through a background simulator: `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`. Cancellation is limited to `PLACED` or `ACCEPTED`.
- Genie uses the same server-side tool implementations and returns a streamed response with a readable tool trace. Provider errors are surfaced to the client; ordering tools remain available without a configured model provider.
