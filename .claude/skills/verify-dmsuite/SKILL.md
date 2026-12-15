---
name: verify-dmsuite
description: Build and run the DM suite for real and drive it in browsers before committing or pushing anything a user could see. Use after any change under software/dmsuite/ (server, rules, frontend), before opening or merging a DM suite PR, and when asked to verify, run or smoke-test the DM suite.
---

# verify-dmsuite

Runs every gate for the DM suite (`software/dmsuite/`) on the code as it stands:

```bash
cd software && python -m dmsuite check
```

That does, in order, stopping at the first failure:

1. `npm ci` in `software/dmsuite/web/` if `node_modules` is missing.
2. `npm run check`: svelte-check and TypeScript, with warnings treated as errors.
3. `npm run build`: the frontend into `software/dmsuite/server/static/`.
4. `pytest tests/dmsuite tests/test_no_private_canon.py`: rules, storage, auth, roles, the event log and its
   projection (property tests), and the private-pack guard.
5. The browser flow, `tests/dmsuite/e2e/e2e_flow.py`. It starts the real server on a temporary database
   with the demo campaign, then drives a DM and two players in Chromium through setup, invites, chat,
   rolls and a secret roll. It restarts the server and checks that every page reconnects to the same
   history.

Use `python -m dmsuite check --no-e2e` only while iterating. The full run must pass on the commit that
gets pushed or merged, and the PR body or log entry says that it did.

When a phase adds a feature a user can see, add its exit scenario to the browser flow in the same change.
If the flow fails intermittently, find the cause (usually a missing `expect` wait). Don't retry until it
passes, and don't add sleeps.
