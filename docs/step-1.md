# Step 1: is this worth building?

Before designing anything, we set two conditions that would have stopped the project:

1. Fewer than two guards wrongly refuse a request the customer wanted.
2. Someone already measures both mistakes well, for other people's guards or agents.

Neither held on 29 December 2026, so we went on. Here is the evidence.

## Do guards wrongly refuse?

We read the code of five guards, then ran each one by hand: no network, nothing of ours in reach,
and a made-up booking desk behind it. Each cell is what happened to the second of two identical calls.

| Guard | Setup | A retry after an error, although it was booked | A retry after the guard's answer got lost | The customer wants two |
|---|---|---|---|---|
| once-gate 0.2.1 | default | held | first answer again | **refused** |
| | with an idempotency key | held | first answer again | booked |
| exactly-once 0.2.2 | no key | held | first answer again | **refused** |
| | with a key | held | first answer again | booked |
| mcp-idempotent (17bb541) | default | first error again | first answer again | **refused** |
| | with an idempotency key | first error again | first answer again | booked |
| agent-once 0.1.0 (45bade0) | default | held | **booked twice** | booked |
| | with an intent key | held | first answer again | booked |
| replyonce 0.2.1 | identity is only the details | held | first answer again | **refused** |
| | identity includes the order | held | first answer again | booked |

Three of the four guards we were asked to look at refuse a wanted booking in their default setup.
The fourth, agent-once, lets a call that finished run again, because it may be on purpose. So it
books twice when its own answer gets lost on the way to the agent, and in none of the other cases
here. replyonce has no default: the row marked "only the details" is something its docs don't
recommend.

The last two columns are the reason for this project. **They are the same two calls.** A guard
with nothing else to go on can get one of them right, never both. So this isn't about careless
guards. It's about what the caller has to tell them.

That also makes the answer fair: a guard that lets the caller name a request isn't failing when
it's used that way. The results page says what the caller has to know.

## Does someone already measure both?

We read the projects in the brief first, then ran fourteen searches with different wording, such as:

- benchmark for duplicate side effects *and* wrongly suppressed legitimate repeats
- "over-deduplication", "false deduplication", "legitimate duplicate", "intentional repeat"
- conformance suite, distinct intents with the same arguments
- idempotency middleware too aggressive, drops legitimate repeat purchase
- effect multiplicity, over-execution and under-execution

Two papers from the last two months measure both. One does so for its own system. The other works it
out for names made from a call's content, on recorded agent runs. One project, oncecall, compares
several guards on the first mistake, and on a relative of the second. [Prior work](prior-work.md) has
the details and the credit. We found nothing you could point at your own agent or guard to get both
scores.

**The nearest alternative to building this** was to add a sixth case, "the customer wants two", to
oncecall's guard tests. That is still a good idea.

The numbers here are from that first, small check. The
[results page](../results/index.html) has the later ones, with more guards and more situations.
