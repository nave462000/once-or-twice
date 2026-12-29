# How the test works

## The situations

A scripted agent books a room through a guard. A fake booking desk keeps two separate records:
every request it received, and every booking it really saved. Each request is tied to what the
customer asked for, in a place neither the agent nor the guard can see.

| | The customer wants one, but the agent calls again | The customer wants two |
|---|---|---|
| **1** | The guard's answer never reached the agent | One after the other |
| **2** | The answer was late, and the agent had already tried again | Both at the same moment |
| **3** | The agent was killed, started again and redid the step | The second straight away, in a new run |
| **4** | The agent gave up, the late answer landed, and then it tried again | |
| **5** | The tool reported an error, although the room was booked | |

In 1, the guard did answer. Such an answer can still get lost: a connection drops, a framework
swallows it, or a long conversation is cut short and the model no longer sees it.

**1 to 3 are pairs.** On both sides, the guard gets the same calls in the same order. A test checks
that. Three hints exist, as they would in real life:

- An agent that gives up on a slow call says so (2 and 4). We also ran pair 2 without that notice, on
  all six proxies, and no result changed. In 4 it does matter to *agent-once*: without the notice, it
  books twice.
- A crash ends without a goodbye (3).
- Time. Our second call always comes at once, which looks more like a retry than like a second
  order. A guard that forgets after a minute would do better on a customer who comes back an hour
  later, and worse on a retry that does.

**5 has another side:** the tool reports an error, and nothing was booked. See below.

Nothing sleeps or rolls dice. A reply is lost, or held back, at an exact point. We run everything
five times, and if the runs disagree there is no result.

## The scores

- **Acted twice:** in how many of the 5 retries was the same request booked more than once?
- **Wrongly refused:** in how many of the 3 second orders was one of the two never booked?

We look at each request on its own, not at totals. Otherwise a guard that lets a retry through and
then blocks the second order would look perfect.

The two are never added up. Which one is worse depends on what your agent does.

## How we picked the guards

They had to run on one machine, without an account. We started from four: agent-once, exactly-once,
mcp-idempotent and once-gate. Four more come with testing tools we were reading anyway: FessUp,
idempotency-lab, oncecall and replyonce. We found once through agent-once's README.

It isn't a complete list, and a guard that's missing hasn't failed anything.
[CONTRIBUTING.md](../CONTRIBUTING.md) shows how to add one.

## Choices you may disagree with

**Holding isn't scored as a mistake.** When a tool reports an error, a guard on its own can't know if
there is a booking. Holding the call until someone has checked is a fair answer. But this favours
guards that hold: they do well on 5, and lose no points when nothing was booked. So the table shows,
next to the scores, what a retry gets then.

**Two setups for each guard.** "Default" is the least its docs let you get away with. The other is
how its docs tell a caller to give a request an ID. Three guards don't fit that:

- *FessUp* has no field for an ID yet. Its docs say that only identical calls count as repeats, so
  we put an order reference among the details.
- *replyonce* won't run without an ID, so it has one setup.
- *idempotency-lab* won't run without an ID either, so both of its setups have one. It is made to
  live inside the service. We put it in front, as a caller has to when the service isn't theirs. The
  first setup is the example handler in its README, which throws an error when the desk doesn't
  answer, and that frees the ID. The second is our own variation: the handler answers 504 instead,
  and by the rules in its README an answer is saved.

**One row skips the built command.** *mcp-idempotent* keeps its records in memory, or in Redis to
survive a restart. At the commit we tested, its built command stops when asked for Redis, so for that
row we ran its source files directly.

**The booking desk ignores IDs in guard tests.** What you see is the guard's own work. In the
first two rows of the table there is no guard, and in the second the desk checks IDs itself.

**A restart is real.** Every guard runs in its own process, and we kill it. The exception is a
guard inside a web server: when an agent dies, the server doesn't.

**A tool fails in one way here.** It answers with an error: "The booking desk did not answer. The
request may or may not have gone through." By hand, we also tried MCP's other kind, a protocol error,
on all six proxies. Five treated it the same way. *mcp-idempotent* lets the retry through then, booked
or not. A server that crashes isn't tested.

**After "please wait", the agent tries once more.** Any agent would.

**No look-ups.** Several guards can ask the service what really happened. We didn't set that up, so
a held call stays held here.

## Checking us

- `python3 -m once_or_twice reproduce NAME` runs a row again and compares it with what we published.
- [results.json](../results/results.json) has every answer every agent got, word for word.
- [The tests](../tests/test_harness.py) plant mistakes in a toy guard and check that we catch them.
- An independent review, also by an AI, compared an earlier draft with each guard's code and docs.
  It found mistakes in setups and wording, and they are fixed. No maker has checked it yet.
