# CLAUDE.md

Guidance for working in this repository (an AI assistant reads this first; a new
engineer should too).

## Working directive

When a change could be done the "normal" way or a more expert way, **propose and
implement the expert way** and say what the trade-off is, briefly, so the pattern
teaches. Don't silently ship the basic approach.

## Architecture in five lines

- **API → services/selectors → models.** Resolvers and views are thin; every rule
  lives in `services.py`, every read in `selectors.py`; services raise
  `apps.core.exceptions.ApplicationError` subclasses with a status code.
- **Dependencies flow one way** and `make lint` (import-linter) enforces it:
  `your apps → example → sso → authentication → users → workflows → audit →
  rbac | notifications | attachments | configuration → core`. Lower layers react to
  higher ones through signals (`users.signals`, `workflows.signals`) and the hooks
  in `apps/core/hooks.py`, never by importing upward.
- **Apps plug in through registries, not central files:** `permissions.py`,
  `status_codes.json`, `settings_catalogue.py`, `notifications.py`, `schedule.py`,
  `workflows.py`, `seed.py`, `queries.py` / `mutations.py`. One line in
  `config/modules.py` + `INSTALLED_APPS` (`make app` does it).
- **One envelope:** `Response.build_response(...)` → `{status, code, message, data,
  dataList}`; `Page.build_response(...)` adds `content`, `page`. Codes + EN/SW
  messages live in each app's `status_codes.json`; foundation `8000–9999`, business
  `10000+` in a band declared on the `AppConfig`.
- **Models** subclass `apps.core.models.BaseModel` (UUIDv7 `uid`, timestamps, actor
  FKs, soft delete, audited automatically). `objects` hides deleted rows;
  `all_objects` shows them.

Full detail: `docs/ARCHITECTURE.md`; the app contract: `docs/ADDING_AN_APP.md`.

## Conventions the build enforces

- Resolver decorators innermost-first: `@has_permission(...)` / `@authenticated()`,
  then `@log_errors_and_warnings`. For mutations `@classmethod` is outermost.
- Every permission a resolver requires is declared in a `permissions.py`; every
  declared permission is checked somewhere; `permissions=['…']` in a field
  description names real codes (`tests/test_api_contract.py`).
- Operation names are unique across apps.
- `docs/schema.graphql` and `docs/WORKFLOW_CATALOGUE.md` are generated — run
  `make schema` / `make workflow-docs` after changing the API or a design; a stale
  file fails the tests.
- `requirements/*.txt` are compiled with hashes from `*.in` (`make deps`); never
  edit them by hand.
- Config comes from the environment via `django-environ` with safe defaults; never
  hard-crash on a missing key outside `config/checks.py`.
- Lines that exist only for an optional module carry `# module:<name>` at the end
  (in `.env.example`: on the line before). `scripts/init_project.py` removes
  modules by those markers — keep every such statement on one line.
- Secrets in the database live in `*_encrypted` columns through
  `apps.core.crypto`; `manage.py rotate_secrets` finds them by that suffix.
- Notifications go through `notification_services.queue(...)` (deferred to commit)
  or `send_now(...)`; deep links come from `notifications.routes`.
- Foundation tests never depend on the example app; it can be removed.

## Security invariants (guard tests + system checks)

1. Only first-party tokens (`read`/`write` scope) authenticate the API
   (`FirstPartyOAuth2Backend`); SSO identity tokens never do.
2. Every DRF view needs a first-party token unless listed in `PUBLIC_DRF_VIEWS`
   (`tests/test_security_guards.py`).
3. Account gates are checked on every bearer request; flipping one revokes sessions.
4. Unexpected errors answer `9004` + request id, never the exception text.
5. Production refuses to start with a development default (`config/checks.py`).
6. A file's address is not a permission: every read asks the purpose's policy.

## Commands

```bash
make init / make run / make worker / make beat      make up (postgres, redis, mailpit)
make test / make test-fast / make cov               make lint / make format / make typecheck
make check          # django checks + generated files current + migrations written
make ci             # everything the pipeline runs
make app name=…     # scaffold a business app        make schema / make workflow-docs / make seed
```

Settings modules: `config.settings.development` (default) · `.testing` (pytest) ·
`.production`.
