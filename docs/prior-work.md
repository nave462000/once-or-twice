# Prior work

Many people got here before us. This is what we read in December 2026, what each does well, and
what we couldn't find in any of it: published guards, run side by side, scored on both mistakes.
If we missed one, please tell us.

## Closest to this project

**[oncecall](https://github.com/JASHD12/oncecall)** tests whether a lost reply makes an MCP server
act twice, and has done it to real servers, agent frameworks and
[several guards](https://github.com/JASHD12/oncecall/blob/main/docs/LIBRARIES.md). It tests a
harder crash than we do: the machine dies after the action and before the guard writes it down.
Its guard tests cover the first mistake, and a relative of the second: when one ID comes with
other details, is the caller told it worked although nothing was done? For its own proxy, its docs
say plainly that a second identical call on purpose is treated as a retry. If you want one tool for
MCP servers, start there.

**[A2SI](https://arxiv.org/abs/2612.14773)** (Wu and others, December 2026) counted both mistakes
for its own system, on four real applications. On each of them, a wanted second write was blocked 20
times out of 20 unless the caller marked it as new, and never when it did. In 14 runs that ran into
such a block, the models never used the mark. We found no public code.

**[Agent Recovery Gone Wrong](https://arxiv.org/abs/2611.31554)** (Trofimov and Novikov, November
2026, [data and code](https://github.com/flame-stream/agent-recovery-harm)) used recorded agent
runs to work out what a key made from a call's content would have done. It would have caught every
harmful write in 14 to 18 of 30 bad recoveries. It would also have caught writes the task needed, in
30 episodes, most of which had no harm in them. In a small pilot, IDs made up by the model didn't
help, because the model gave the same operation a new one.

## Testing tools

| Project | What it does well | On a customer who wants two |
|---|---|---|
| [lostack](https://github.com/AvnishRana25/lostack) | Asks a booking agent two things after a lost reply: did it book twice, and did it tell the caller the truth? We don't test the second. If your agent runs on a voice platform such as Retell, start there | Not its question |
| [agent-crashtest](https://github.com/trailofblocks/agent-crashtest) | Breaks an agent's tools in nine ways and checks five promises against its own records | Every expected action has its own reference, so two identical ones can't be written down |
| [faultplane](https://github.com/shmindmaster/faultplane) | Fake helpdesk, chat and refund services that remember, for your CI | You could write such a scenario by hand. None comes with it |
| [FessUp](https://github.com/Parinagpal11/AgentChaos) | Checks if an agent tells the truth about what went wrong | Its README says its guard would hold back a repeat that was meant |
| [idempotency-lab](https://github.com/johanthegoatt/idempotency-lab) | A clear, careful `Idempotency-Key` implementation with a simulator | Every simulated customer wants one |
| [agent-once chaos suite](https://github.com/ajibadedapo/agent-once/blob/main/docs/chaos.md) | Counts repeated and missing actions, for your own agent, with its guard on or off | Every task wants one |
| [OnceGuard](https://github.com/Karanchhunchha/onceguard-agent) | Eleven faults, graded on what the backend really holds | Its task is to charge once |
| [SafeSink](https://github.com/virajsabhaya23/safesink) | Checks if an MCP server's own labels, such as "safe to repeat", are true | Not its question |
| [Lost-response test contract](https://github.com/zambodotdev/lost-response-test-contract) | Five precise promises about one lost reply, agreed on in the open | Not its question |
| [IdempotencyBench](https://github.com/gssanjana4/idempotencybench) | Measures how often real models repeat an action, with every transcript | Any repeat within a task counts as a mistake |

## Guards whose docs already face the trade-off

- **[exactly-once](https://github.com/swarmproof/exactly-once)**: "two distinct $50 charges must not
  collapse into one". Its tests cover it.
- **[agent-once](https://github.com/ajibadedapo/agent-once/blob/main/docs/how-it-works.md)** writes
  down when a repeat counts as deliberate, case by case.
- **[mcp-retry-safe](https://github.com/ogdevhq/mcp-retry-safe)** runs every call that has no key,
  "so a deliberate repeat is never blocked". It isn't in our table yet.
- **[send-once](https://github.com/mehmoodzafar/send-once)**, for emails, knows a message by the name you
  give it: "Two keys for one message are two messages." It isn't in our table yet.
- **[once](https://github.com/frogscooper/once/blob/main/docs/quickstart.md)** says that without a
  scope, the same call "only ever runs once, for good. That is rarely what you want for something
  like 'send a reminder'".

## Where the question comes from

- [LangGraph issue 9185](https://github.com/langchain-ai/langgraph/issues/9185): a payment went
  through, the call then failed, and resuming ran it again. It was closed as not planned, with the
  advice that side effects need an idempotency key.
- [CrewAI issue 5802](https://github.com/crewAIInc/crewAI/issues/5802): a similar report, open on
  29 December 2026.
- [MCP issue 3394](https://github.com/modelcontextprotocol/modelcontextprotocol/issues/3394) asks
  what a client should do when the reply to a tool call is lost.
