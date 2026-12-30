# Starter issues

Each of these would change what a reader can learn, or who can use this. Pick one, and say so in
an issue so nobody does it twice.

## 1. Add mcp-retry-safe

**Why:** every guard in the table that runs without an ID blocks at least some repeats.
[mcp-retry-safe](https://github.com/ogdevhq/mcp-retry-safe) does the opposite: a call with no key
always runs. It's the design our table is missing.
**Start:** it wraps a tool inside a TypeScript MCP server, so you need a small server of your own
next to the guard's file, as [idempotency_lab.mjs](../once_or_twice/guards/idempotency_lab.mjs) does.
**Done when:** its rows are in the table, with its docs linked.
**For:** anyone choosing a guard.

## 2. Test what happens when a guard forgets

**Why:** all our second calls come at once, inside every guard's memory. A retry can come after an
hour, and so can a second order. FessUp's guard remembers for a minute, mcp-idempotent for ten.
**Start:** no sleeping. Most of these guards let you set the window (`--dedupe-window`, `--ttl-ms`,
`retryWindowSeconds`), and some let you pass in a clock.
**Done when:** two new situations, a late retry and a late second order, run for at least three guards.
**For:** people who build guards.

## 3. Let guards look before they answer

**Why:** after an error, most guards here hold a retry until a person has checked. Several can ask
the service instead (`readBack` in agent-once, `read_back` in oncecall, a reconciler in once-gate and
replyonce, a prober in exactly-once). We didn't set that up, so the table undersells them.
**Start:** the fake services already let anyone read what is saved. Beware of the trap: a look-up by
details finds the first of two identical bookings.
**Done when:** a third setup, "with a look-up", for two guards or more.
**For:** anyone choosing a guard: it decides how often someone has to step in.

## 4. Let the tool fail in more ways

**Why:** our tool fails in one way: it answers with an error. By hand, we saw that one guard treats
MCP's other kind, a protocol error, differently, and that would change its score. A server that
crashes in the middle of a call may be a third case.
**Start:** `call_tool` in [mcp_front.py](../once_or_twice/mcp_front.py), and `lost_before_guard` in
[situations.py](../once_or_twice/situations.py).
**Done when:** the table counts retries after a protocol error and after a crash, for every proxy.
**For:** anyone choosing a guard.

## 5. Put a real model in the caller's seat

**Why:** this is our biggest caveat. Our scripted agents never lose an ID. Does a model keep it?
**Start:** write an agent for `python3 -m once_or_twice agent --repeat 20` that runs a small local
model. If the model runs as its own server, `--allow localhost:PORT` lets the agent reach it. Keep the agent in
`examples/`, and keep it optional: nobody should need a model to use this project.
**Done when:** the example prints how often the model booked twice, and how often it lost the ID.
**For:** engineers whose agents book, pay or send things.

## 6. Make it work on Windows

**Why:** we never tried it there. Killing a guard and everything it started works differently.
**Start:** `_stop` and `_signal` in [runs.py](../once_or_twice/runs.py).
**Done when:** `python -m unittest` passes on Windows, and the README says so.
**For:** engineers on Windows.
