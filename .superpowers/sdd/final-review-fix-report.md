# Final Whole-Branch Review — Fix Report

Branch: `worktree-language-agnostic-stacks`
Date: 2026-08-08

This report covers the four fixes applied in response to the final whole-branch
code review of the language-agnostic stacks plan
(`docs/superpowers/plans/2026-08-08-language-agnostic-stacks-plan.md`).

## Fix 1 (Critical): `stacks/**` missing from Electron packaging manifest

**Problem:** `package.json`'s `build.files` array did not include the new
`stacks/` directory, which `services/stack_registry.py` reads at runtime to
resolve project stacks. In a packaged Electron build, the directory would be
missing entirely, causing `list_stacks()` to return `{}` and
`seed_project_template` to crash with an `AttributeError`.

**Fix:** Added `"stacks/**"` to `package.json`'s `build.files` array,
immediately after `"services/**"`.

```diff
       "services/**",
+      "stacks/**",
       "llm.py",
```

## Fix 2 (Critical): committed frontend bundle never rebuilt after "Suggest stack" button was added

**Problem:** `api/static/` is a tracked, committed directory containing the
pre-built Vite output served by `api/main.py`. Task 8 of the plan added a
"Suggest stack" button to `frontend/src/App.vue` but never rebuilt and
committed the compiled output, so the running app still served the old
bundle with no Suggest Stack button.

**Commands run:**

```
node --version
# v20.19.4 (sufficiently new for Vite 6; no nvm switch needed)

npm run build:ui
```

**Build output:**

```
> wacko-inc-os@0.1.0 build:ui
> vite build --config frontend/vite.config.js

vite v6.4.3 building for production...
transforming...
✓ 1770 modules transformed.
rendering chunks...
computing gzip size...
../api/static/index.html                   0.54 kB │ gzip:  0.32 kB
../api/static/assets/index-DpSebilW.css   13.99 kB │ gzip:  3.29 kB
../api/static/assets/index-CDTLkzqf.js   163.65 kB │ gzip: 50.78 kB
✓ built in 2.27s
```

Staged with `git add -A api/static/`, which correctly picked up:
- new file `api/static/assets/index-CDTLkzqf.js`
- rename `api/static/assets/index-CvEakDjZ.css` → `index-DpSebilW.css`
- deletion of the stale `api/static/assets/index-Dv1WHEsp.js`
- modified `api/static/index.html`

**Verification command and output:**

```
$ grep -c "stacks/suggest" api/static/assets/index-CDTLkzqf.js
1
```

Non-zero — confirms the new bundle contains the "Suggest stack" button's
API call, unlike the previously-committed bundle (which had a count of 0).

## Fix 3 (Important): `suggest_stack_for_goal` could suggest the "auto" pseudo-stack itself

**Problem:** `suggest_stack_for_goal` built its LLM candidate list from
`load_stacks()`, which includes the `auto.json` pseudo-stack, and its
no-match fallback was also `DEFAULT_STACK_KEY` ("auto"). This meant the LLM
could be offered "auto" as a choice and the function could resolve to
"auto", which has an empty `seed_files`, producing a project with zero
scaffolding. The old deleted `choose_template_from_goal` never returned
"auto" — it always fell back to `"fastapi-vue"`.

**Fix in `services/stack_registry.py`:**
- Built the LLM-facing `options` string from `candidates = {k: v for k, v in stacks.items() if k != DEFAULT_STACK_KEY}`.
- Changed the matching loop to iterate over `candidates` instead of `stacks`, so a reply of "auto" cannot match.
- Changed the final fallback to `"fastapi-vue"` if registered, else `DEFAULT_STACK_KEY` defensively.

**Test updates in `tests/test_foundation_services.py`
(`test_suggest_stack_for_goal_returns_registered_key_or_falls_back`):**
- Changed the unavailable-LLM-response fallback assertion from `"auto"` to `"fastapi-vue"`.
- Added a new assertion mocking `run_model` to return literally `"auto"`, confirming it still falls back to `"fastapi-vue"` rather than being accepted as a match.

## Fix 4 (Important): unguarded `None` crash in `seed_project_template`

**Problem:** `template = get_stack(selected_stack) or get_stack(DEFAULT_STACK_KEY)`
could evaluate to `None` if the stack registry were empty (e.g. missing
`stacks/` directory, the exact failure mode Fix 1 addresses for packaged
builds), causing an opaque `AttributeError` on the next line.

**Fix:** Added an explicit `None` check immediately after that line, raising
a clear `RuntimeError` naming both the requested stack and the fallback key,
and pointing at the `stacks/` directory as the likely cause.

## Verification

**Targeted tests:**

```
$ python -m unittest tests.test_foundation_services.FoundationServiceTests.test_suggest_stack_for_goal_returns_registered_key_or_falls_back tests.test_foundation_services.FoundationServiceTests.test_seed_project_template_writes_files_and_blocks_on_missing_toolchain -v

test_suggest_stack_for_goal_returns_registered_key_or_falls_back ... ok
test_seed_project_template_writes_files_and_blocks_on_missing_toolchain ... ok

Ran 2 tests in 0.140s

OK
```

**Full suite:**

```
$ python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests

Ran 66 tests in 1.426s

OK
```

No failures; the known intermittent `test_database_backup_restore_rolls_back_local_state` flake did not occur on this run.

## Commit

All four fixes (plus the frontend rebuild and test update) were committed
together with message:

```
fix: ship stacks/ in packaging, rebuild frontend bundle, and correct auto-stack fallback behavior
```
