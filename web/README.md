# Full Book: the web app

The advisor's side of Full Book. React 19, TypeScript, Vite, React Router and TanStack Query. Styles are plain CSS with custom properties. Fonts are bundled, so the app works offline.

## Run it

Needs Node 22.13 or later, or Node 24.

```sh
npm install
npm run dev:mock     # the whole app with no backend, on http://localhost:5173
npm run dev          # against the real API: /api is proxied to http://localhost:8000
```

`npm run dev` needs the API on port 8000. Either the stack is up (`make up`),
or the backend runs outside its container, as
[docs/configuration.md](../docs/configuration.md#work-on-one-part-outside-its-container)
describes.

`VITE_MOCK=1` is the only setting. With it, the app answers its own API calls from `src/mock`. The mock follows `docs/architecture/contracts.md` section 3: the same six fixed households, the same refusals, the same lanes, the one dropped statement on HH-0042, and the rule that only the supervisor approves a plan in full review. Its rule messages, fact names and audit titles are copied from the backend, so screens are tested against the text they will really get. What the Controls screen shows in mock mode is not a copy: `src/mock/controls.json` is written by the backend. Reloading the page starts the mock again from the overnight state.

## Check it

```sh
npm run typecheck
npm run lint
npm test
npm run build
npm run gen:types    # writes src/api/generated.ts from src/api/openapi.json
npm run check:types  # fails if generated.ts is not what openapi.json gives
```

The API types are not written by hand. From the repository root, `make types` writes `src/api/openapi.json` from the backend's app factory (no server is started) and generates `src/api/generated.ts` from it. `src/api/types.ts` only gives the generated types their names. `make types-check` and CI fail when a checked-in copy is out of date.

## Where things are

| Path | What it holds |
|---|---|
| `src/brand/` | Tokens, type, the component kit, the wordmark, and the brand on one page (`README.md`) |
| `src/api/` | The API types (generated), one typed client interface with an HTTP and a mock implementation, and the query hooks |
| `src/mock/` | The generated book, the scripted plans, a copy of the few policy rules a screen can trigger, the controls as the backend writes them, and the mock API |
| `src/lib/` | Formatting of money and dates, words for every enum, citation numbering, the queue sentence |
| `src/features/` | One folder per screen: queue, review, run, insights, household, audit, controls, plus the shell and the Ask panel |

## What is simulated

- There is no sign-in. The rail switches between two seeded users and sends the choice in the `X-User` header. The server refuses the advisor on a plan in full review, and the screen says so before the click.
- There is no reset button. The demo reset is an admin job: `make demo-reset` in the repository.
- In mock mode there is no model and no database. Ask has prepared answers only, and says so.
- The edit form lists the four model portfolios from the contract, because the API has no call that lists them. The server's policy check still decides.
