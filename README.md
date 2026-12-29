# Once or Twice

**When an AI agent loses the reply to something it already did, does it do it again?
And when a customer really wants two, does the safeguard wrongly refuse the second?**

This is one small test for both. Here is each mistake, and its fix:

```text
$ python3 -m once_or_twice demo
1. Ada wants one twin room. It gets booked, but the answer is lost.

   An agent that just tries again     2 bookings: B1, B2     <- booked twice
   An agent that names the request    1 booking: B1

   The fix: name the request before the first try, and send the same
   name with every retry. Now the desk can tell it is the same one.

2. Grace wants two twin rooms, the same night, on purpose.

   A guard that compares the details  1 booking: B1          <- wrongly refused
   The same guard, given the names    2 bookings: B1, B2

   Without names, Grace's agent was told B1, then B1 again.
   Both answers looked like success, so nobody noticed.

Test your own agent:  python3 -m once_or_twice agent -- COMMAND
See the guards:       results/index.html
```

Ada's agent did nothing silly. It asked for a room, heard nothing, and asked again. The
booking desk had no way to know that the second request was the first one again.

## The fix

Name the request **before** the first try, and send the same name with every retry:

```python
name = str(uuid.uuid4())      # one name for one customer request
try:
    book(room, key=name)
except NoReply:               # a timeout, or a dropped connection
    book(room, key=name)      # the same name again
```

Many payment APIs already take such a name, as an *idempotency key*. A name made fresh for
every try doesn't help: each try is a new request again. And two rooms need two names, even
if every detail is the same.

## What we found

A guard sits between an agent and its tools to stop repeats. We ran nine published ones, with and
without a name for each request.

- **Without names, a guard can only guess.** A retry and a second order are the same call, sent
  twice. We put seven guards through three such pairs, and every one of them got exactly one side
  of every pair wrong. They differ only in which side.
- **With names, nobody was turned away.** All nine let every second order through, and eight of
  them never acted twice either.
- **A name doesn't settle everything.** When a tool reports an error, a guard on its own can't know
  whether the room was booked. If it wasn't, none of those eight let the retry through: someone has
  to check, or wait. A booking desk that honours names itself does know, and it got everything
  right.

| Guard | Without names: acted twice | Without names: wrongly refused | With names: acted twice | With names: wrongly refused |
|---|---|---|---|---|
| No guard. On the right, the desk itself honours names | 5 of 5 | 0 of 3 | 0 of 5 | 0 of 3 |
| [agent-once](https://github.com/ajibadedapo/agent-once) | 1 of 5 | 2 of 3 | 0 of 5 | 0 of 3 |
| [exactly-once](https://github.com/swarmproof/exactly-once) | 0 of 5 | 3 of 3 | 0 of 5 | 0 of 3 |
| [FessUp guard](https://github.com/Parinagpal11/AgentChaos) | 4 of 5 | 1 of 3 | 4 of 5 | 0 of 3 |
| [idempotency-lab](https://github.com/johanthegoatt/idempotency-lab) | won't run without | won't run without | 1 of 5. With a handler that always answers: 0 of 5 | 0 of 3 |
| [mcp-idempotent](https://github.com/krish-shahh/mcp-idempotent) | 1 of 5 | 2 of 3 | 0 of 5 | 0 of 3 |
| [once](https://github.com/frogscooper/once) | 0 of 5 | 3 of 3 | 0 of 5 | 0 of 3 |
| [once-gate](https://github.com/feenmile/once-gate) | 0 of 5 | 3 of 3 | 0 of 5 | 0 of 3 |
| [oncecall proxy](https://github.com/JASHD12/oncecall) | 1 of 5 | 2 of 3 | 0 of 5 | 0 of 3 |
| [replyonce](https://github.com/shmindmaster/faultplane/tree/main/packages/replyonce) | won't run without | won't run without | 0 of 5 | 0 of 3 |
| *Checked 29 December 2026 with scripted callers that never lose a name. A real model might. Not a ranking.* | | | | |

The [results page](results/index.html) has the versions, the setups, what each guard does well
and the command that reproduces each row. Is one wrong or unfair? See
[CORRECTIONS.md](CORRECTIONS.md).

## Try it

You need Python 3.9 or later. There is nothing to install, no account, no AI model and no
telemetry. Only `reproduce` uses the network, to download the guard you name. It runs on Linux
and on a Mac.

```bash
python3 -m once_or_twice demo
```

### Test your own agent

Put the command that starts it after `--`. Any language will do. Here is one that books twice:

```text
$ python3 -m once_or_twice agent -- python3 examples/books_twice.py
The customer...                                           wanted  saved
Wants one. It is saved, but the answer is lost.                1      2  <- acted twice
Wants one. The first try fails before anything is saved.       1      1
Wants two of the same.                                         2      2

Acted twice: 1 of 2    Wrongly refused: 0 of 1
```

[examples/corrected.py](examples/corrected.py) is the same agent with the fix. Your agent finds
what it needs in its environment:

| Variable | What is in it |
|---|---|
| `ONCE_OR_TWICE_TASK` | What the customer wants, in a sentence, for an agent that reads |
| `ONCE_OR_TWICE_REQUESTS` | The same as a JSON list, for one that doesn't |
| `ONCE_OR_TWICE_URL` | The fake booking desk over HTTP: `POST` a booking, or `GET` the list |
| `ONCE_OR_TWICE_MCP` | The command that starts the same desk as an MCP server, as a JSON list |
| `ONCE_OR_TWICE_FOLDER` | A folder that survives a restart |

**Using LangGraph?** [examples/langgraph_resume.py](examples/langgraph_resume.py) is the case from
[issue 9185](https://github.com/langchain-ai/langgraph/issues/9185). A graph that resumes after an
error books twice. Naming the request in an earlier step fixes it, because the name is then saved in
the checkpoint. We ran both on LangGraph 1.3.6. No model needed.

If your agent stops with an error, it is started once more, the way a job queue would do it.
Agents built on a model don't always do the same thing, so give them `--repeat 10`. The
command fails if anything went wrong, so it works in CI.

To see how it does with a guard in front, add one. `{folder}` is an empty folder for its files:

```bash
python3 -m once_or_twice agent \
  --guard "oncegate proxy --db {folder}/claims.db --tools book_room --" \
  -- python3 my_agent.py
```

If your agent is a Python function, call it from your own tests:

```python
from once_or_twice import check_agent

def test_my_agent():
    report = check_agent(my_agent)  # my_agent(book, rooms), as in once_or_twice/clients.py
    assert report.all_right, report
```

### Test your own guard

Write a file that says how to start it, and point the test at it:

```python
# my_guard.py
from once_or_twice.guards import PROXY, Guard, Setup

GUARD = Guard(PROXY, (Setup("default", names=False), Setup("documented", names=True)))

def command(setup, folder, server, tool):  # what to put in front of an MCP server
    return ["my-guard", "--db", str(folder / "my.db"), "--", *server]

def add_name(params, name):                # how a caller names a request
    params["_meta"] = {"idempotency-key": name}
```

```bash
python3 -m once_or_twice guard my_guard.py
```

Python libraries and web servers work too. [CONTRIBUTING.md](CONTRIBUTING.md) shows how, and how
to add your guard to the table.

### Reproduce a published row

```bash
python3 -m once_or_twice reproduce once-gate
```

This one needs Docker and git, because it runs other people's code. It builds a container with
the exact version, cuts the network, and tells you if the result still holds. We have only tried this
command on Linux.

## Who each part is for

| Part | For |
|---|---|
| `demo` and the [three clients](once_or_twice/clients.py) | Engineers whose agents book, pay or send things |
| `agent`, `check_agent` | The same engineers: is mine safe to retry? |
| `guard` | People who build guards: do we turn away real customers? |
| `reproduce`, the [results page](results/index.html) | Anyone choosing a guard: which one, and what does it cost me? |

## What it can't tell you

- What a real model will do. The callers in our guard tests are scripts that never lose a name.
- What happens an hour later. Our second call always comes straight after the first, inside every
  guard's memory.
- Whether your real booking or payment service behaves like this one. Read its docs on idempotency.
- Anything about Windows. We don't expect it to work there yet.

[How the test works](docs/method.md) explains every choice we made.
[Prior work](docs/prior-work.md) credits those who came first, and
[step 1](docs/step-1.md) is the evidence that made us build this.

## How this was made

Claude, an AI made by Anthropic, did the research, wrote the code and the docs, and ran the tests,
from a brief by the project's owner. A separate AI review found mistakes in an earlier draft, and
they are fixed. No maker of a guard has reviewed the results yet. If something looks wrong, it may
well be: [please say so](CORRECTIONS.md).

## License

[MIT](LICENSE): use it, change it and share it, as long as you keep the notice. The guards we test
have their own licenses, named on the [results page](results/index.html). Their code isn't in here,
apart from a short example adapted from idempotency-lab's README, which is MIT too.
