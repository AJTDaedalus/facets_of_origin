# Review: DM suite Phase 0 (feat/dmsuite-p0)

Every finding below was reproduced with a short probe run from `software/` against the fixtures in
`tests/dmsuite/conftest.py` (probe file kept outside the repo; nothing in the worktree was edited). Paths are
relative to `software/dmsuite/`. Tags: Important, Nit, Pre-existing (none found).

Checked and found sound: invite single-use under two racing registrations (both run on the one writer thread),
bad-invite registration rolls the new user back, campaign-root prefix confusion and symlink escapes
(`is_inside` compares resolved paths), JWT algorithm pinning and epoch check, REST route role checks, DM/codm
invite limits, and Svelte output (no `{@html}` anywhere, every payload is text-interpolated).

## R1. Open sockets keep a stale role, membership and session (Important)

`server/ws.py:48-54` (`broadcast` uses `conn.viewer`), `:66-71` (`current_viewer` is the only refresh and runs
only when that same socket sends a command), module docstring line 14 ("a removed or demoted member loses
access at once").

Sequence: codm opens a socket. DM `PATCH /members/{uid}` to `spectator`, then `DELETE` the member. A player then
sends `{"type":"chat","text":"secret whisper","to":"gm"}`. The removed codm's socket receives the whisper
(`audience: "gm+3"`, passes `can_see` because the cached viewer is still `codm`), and afterwards still receives
every `audience: "all"` event. A logged-out user (`POST /auth/logout`, then `/api/me` is 401) can still send a
chat on their old socket and get `{"type":"ack"}`.

Expected: GM-only events stop at demotion or removal, and a logout or token expiry ends the socket. A removed
co-DM silently reading player whispers and secret rolls defeats D-S4.

Fix: on role change, member removal and logout, have the hub find that user's `Conn`s, update
`conn.viewer` or close with 4403. Also store the token's `exp` and epoch on `Conn` and close at expiry. Cheaper
alternative: re-read membership once per broadcast per distinct user.

## R2. Passwords over 72 bytes crash registration and bootstrap with a 500 (Important)

`server/auth.py:17-18` (`hash_password`), called from `server/routes/auth.py:69` and `:80`; limits are
`max_length=200` characters in `Credentials`.

Input: `POST /api/auth/bootstrap {"username":"adminx","password":"a"*100}`. With bcrypt 5.0.0 (installed) this
raises `ValueError: password cannot be longer than 72 bytes` inside the writer thread and the request returns
500. A multi-byte passphrase of only 25 characters does the same. `check_password` catches the ValueError, so
such a login just fails. Longer passphrases are what a password manager produces, so this blocks real users and
(at bootstrap) the owner.

Fix: pre-hash (`base64(sha256(pw))`, the usual workaround) or reject over 72 UTF-8 bytes with a 422 in the
model validator, and keep the limit consistent in `Login`.

## R3. Resync truncates before filtering, so a player can permanently miss events (Important)

`table/events.py:50-53` (`visible_since`: `.limit(5000)` is applied in SQL, `can_see` afterwards), used by
`server/routes/campaigns.py` (events route), `server/ws.py:150`.

Input: a campaign whose first 5000 events are GM-only (`audience: "gm"`), then one `"all"` event at seq 5001
(reproduced by calling `append` directly). A player's `GET /events?since=0` returns `[]` and the WebSocket
`welcome` has `events: []`, `last_seq: 5001`. `web/src/lib/table.ts:78-81` only advances `lastSeq` from events it
accepts, so it stays 0; the next live event (seq 5002) sets `lastSeq = 5002` and seq 5001 and everything
visible after the window is never fetched. GM-heavy campaigns (secret rolls, whispers) reach this in normal use,
and the page also has no way to ask for the next window.

Expected: the player receives seq 5001, or is told there is more.

Fix: filter in SQL (`audience IN ('all', 'gm+<uid>')` for non-GMs, no filter for GMs), return `has_more`, and
have the client loop with `since = last returned seq` until it is false. Use `last_seq` from the same query
snapshot (see R9).

## R4. The login limiter is keyed on the peer address, which is the tunnel (Important)

`server/routes/auth.py:89` (`limiter.check(request.client.host ...)`), `server/auth.py:80-97`.

Behind a Cloudflare Tunnel every request comes from the local `cloudflared` process, so `client.host` is one
address for the whole world (no code reads `CF-Connecting-IP` or `X-Forwarded-For`; grep finds none). With the
default `5/minute`, five junk logins by anyone lock every legitimate user out of `/auth/login` for a minute.
Probe: 5 logins for unknown names from one client, then the real DM's correct password returns 429. Also the
limiter counts successful logins, and `hits` keeps an empty deque per key forever.

Fix: key on the `CF-Connecting-IP` header when the peer is loopback (or run uvicorn with
`proxy_headers=True, forwarded_allow_ips="127.0.0.1"`), and add a per-username bucket so one attacker can't
exhaust the global one. Count failures only.

## R5. Unauthenticated registration can stall the single writer for seconds (Important)

`server/routes/auth.py:76-84` (bcrypt runs inside the `create(s)` closure, which executes on the one writer
thread), `storage/db.py:61-67`. `/auth/register` and `/auth/bootstrap` have no rate limit.

Input: any client POSTs `/auth/register` with an invalid invite and a fresh username. The hash (about 0.46 s at
12 rounds on this box) is computed on the writer before `use_invite` rejects it. With 10 concurrent requests a
trivial `write_sync` waited 2.8 s, which is the same queue every chat and roll in every campaign goes through.
Note the order: password hashing happens before the invite is even looked up.

Fix: validate the invite first (read-only) and hash outside the writer thread, then do the write; add the
limiter to register and bootstrap.

## R6. A roll event can be about 60 KB and the log is returned in 5000-event slices (Important)

`rules5e/dice.py:17` (limits are per term, not per expression), `server/ws.py` roll handler, `table/events.py:50`.

Input: `"+".join(["100d1000"]*20)` (179 chars) is accepted. The stored payload (`parts` carries every die) is
63 KB. `100d2!`-style terms can reach the 50-explosion cap per term for more. Each connection may issue 30 per
10 s and there is no per-user or per-campaign cap or pruning, so a player writes roughly 190 KB/s to SQLite, and
the events route and every reconnect then send up to 5000 of them (about 300 MB) into memory and over the
tunnel. A hostile or merely over-eager player degrades the table for everyone.

Fix: cap total dice per expression (for example 100 across all terms), cap `parts` detail in the payload (keep
the text and total, drop per-die lists above a threshold), rate-limit per user not per connection, and cap
response bytes in `visible_since`.

## R7. A GM who accepts an invite demotes themselves, and a codm's invite can do it (Nit)

`server/routes/auth.py:47` (`m.role = inv.role` for an existing member), `:108` (accept route).

Input: codm creates a `spectator` invite; the DM (or anyone, even a codm) opens it while logged in and clicks
"Join": `POST /invites/{code}/accept` returns `spectator` and the DM's role is now `spectator`. The campaign has
no `dm`, and `change_role`/invite routes then 403 for everyone. Invite links are shareable text, so this is easy
to trigger by mistake, and the 400 "can't leave" guard in `remove` shows the intent was that the DM can't lose
the role.

Fix: if the membership exists, never lower the role (or refuse when already a member) and refuse for `dm`.

## R8. Malformed input reaches unhandled exceptions (Nit)

- `server/ws.py:135`: hello that is valid JSON but not an object (`[1,2]`, `"x"`) raises `AttributeError`
  on `hello.get`; the socket dies with a traceback instead of 4400.
- `server/ws.py:137`, `table/events.py:50`, events route: `since` of `10**30` raises `OverflowError: Python int
  too large to convert to SQLite INTEGER` (500 on REST; on the socket it happens after auth). Clamp to int64.
- `server/ws.py:157`: non-JSON text mid-session raises out of `receive_json` (only `WebSocketDisconnect` and
  `RuntimeError` are caught), so the handler errors and closes without a message.
- `server/routes/campaigns.py:34`: `POST /campaigns {"folder":"/x\u0000y"}` raises `ValueError: embedded null
  character` from `resolve()` (500). Admin only.
- `ws.py` reads frames with no size limit besides uvicorn's default and echoes back a client-chosen `cid` of any
  JSON type; cap both.

## R9. `welcome` snapshots `events` and `last_seq` in separate sessions (Nit)

`server/ws.py:149-152`. The two reads are separate sessions on the WAL, so a write can land between them: the
welcome then reports `last_seq` higher than the events it carries. The client ignores `last_seq` today, so the
visible effect is nil, but it will mislead once a gap check is added (R3's fix needs them consistent). Also, an
event committed before `rooms.add` but broadcast after it can arrive both in `events` and as a push; the client
drops it by seq, so only the server contract is loose. Read both in one `session` and one transaction.

## R10. One stalled client blocks every broadcast and every sender in that campaign (Important)

`server/ws.py:48-56` (`broadcast` awaits `send_json` per connection, in sequence, with no timeout) and
`:73-78` (`record` awaits `broadcast` before the sender is acked).

Input: a player opens a socket, completes `hello`, and never reads (or reads very slowly). Once the TCP buffer
is full, `send_json` to that socket never returns. Probe with a `Conn` whose `send_json` sleeps: `broadcast`
did not complete within 1 s and the second, healthy connection received nothing. In production uvicorn applies
flow control, so every command from every player in that campaign waits behind the stalled one.

Fix: give each `Conn` a bounded outgoing queue with its own writer task, and close the connection when the
queue fills or a send exceeds a timeout (for example 5 s).

## R11. Web client: a reconnect timer outlives `stop()` (Nit)

`web/src/lib/table.ts:46-54` (`ws.onclose` schedules `setTimeout(() => this.open(), ...)`; `stop()` at `:33-36`
cannot cancel it and `open()` does not check `stopped`).

Sequence: the socket drops, the 500 ms to 8 s retry is pending, the user navigates to another campaign
(`CampaignPage.svelte:41`, `t.stop()`). The timer fires and opens a new socket for the old campaign that nothing
will ever close. Its `onEvent` is still bound to the shared `events` state (`CampaignPage.svelte:37`), so the
old campaign's events are appended to the new campaign's log, and the `{#each events as e (e.seq)}` key
(`:74`) then collides (seq 1 from both) and Svelte throws a duplicate-key error. Not reproduced in a browser;
the logic is straightforward from the code.

Fix: store the timer id, `clearTimeout` it in `stop()`, and make `open()` return when `stopped`.

## R12. Minor, not worth separate items (Nit)

- `routes/auth.py:89-92`: unknown usernames skip bcrypt, so response time reveals which usernames exist.
  Hash a dummy value on the miss path.
- Invites outlive their creator's role: a codm demoted or removed keeps live invites (`routes/campaigns.py`,
  `invite`); check the creator's current role in `use_invite`.
- `routes/campaigns.py:83-97` (`available`) lists `str(f.resolve())` for symlinked children, so an admin sees
  the resolved path and title of any directory outside the root that holds a `campaign.yaml`. Admin only.
- `web/src/lib/api.ts`: the JWT is in `localStorage`. No XSS sink was found, so this is acceptable, but any
  future `{@html}` makes it a full account takeover; a note in the README or CSP header would help.

## Outcomes (2026-12-15)

All twelve are fixed. Each has a regression test in `software/tests/dmsuite/test_review_p0.py` that failed or
hung before the fix.

- **R1:** the hub tracks connections per user. A role change updates open sockets at once. Removal and
  logout send `{"type": "closed", "reason"}` and close the socket, and token expiry closes it too.
  `test_events_ws.py` now expects the immediate close, not an error on the next message.
- **R2:** passwords over 72 UTF-8 bytes are a 422 with a message.
- **R3:** the audience filter runs in SQL before paging. The welcome carries the first page and `more`,
  and `backlog` pages follow. The REST route pages with an `X-Has-More` header.
- **R4:** limits key on `CF-Connecting-IP` when the peer is loopback. Only failed logins count, in two
  buckets: per address and per username. Empty windows are pruned.
- **R5:** registration checks the invite and the username read-only first, then hashes the password off
  the writer thread. Bootstrap and register are rate-limited per address.
- **R6:** at most 100 dice per expression, and a 50-explosion budget per expression. Roll events drop
  per-die detail above 30 dice and cap their text. The command limit is per user per campaign, across
  sockets.
- **R7:** an existing member can't use an invite (400). Their role is never changed by one.
- **R8:**
  - A non-object hello gets an error and a close.
  - `since` is clamped to the int64 range.
  - Non-JSON frames get an error.
  - A null byte in a folder path is a 400.
  - `cid` is echoed only as a short string.
  - `serve` caps WebSocket frames at 256 KB.
- **R9:** the welcome's events and `last_seq` come from one session.
- **R10:** each connection has a bounded queue and its own sender task with a 5 s send timeout. A client
  that stalls or falls 1000 messages behind is dropped and resyncs on reconnect.
- **R11:** `stop()` clears the pending reconnect timer, and `open()` does nothing once stopped. A
  `closed` message stops retrying.
- **R12:**
  - Unknown usernames check against a dummy hash.
  - Invites stop working when their creator loses the role.
  - `available` skips symlinks that lead out of the root.
  - API and page responses carry a CSP, `nosniff` and `no-referrer`.

Verified with `python -m dmsuite check`: the frontend checks and build, 155 pytest tests, and the browser
flow, which then passed twice more.
