# Once or Twice

**An AI agent books a room, but the reply gets lost. Does it book the room again?
And when a customer really wants two rooms, does the add-on that blocks repeats (a "guard") wrongly
block the second one?**

Once or Twice is a small test for both mistakes. Run it on your own agent or guard, or see how nine
published guards did. Claude, an AI made by Anthropic, [built it and ran the tests](#how-this-was-made).

Here is each mistake, and its fix:

```text
$ python3 -m once_or_twice demo
1. Ada wants one twin room. It gets booked, but the answer is lost.

   An agent that just tries again     2 bookings: B1, B2     <- booked twice
   An agent that sends an ID          1 booking: B1

   The fix: give the request an ID before the first try, and send the same
   ID with every retry. Now the booking desk can tell that it's a retry.

2. Grace wants two twin rooms, the same night, on purpose. Her agent has
   a guard: an add-on that blocks repeats.

   A guard that compares the details  1 booking: B1          <- wrongly refused
   The same guard, with IDs           2 bookings: B1, B2

   Without IDs, the second room was never booked. Grace's agent was told
   B1, then B1 again. Both looked like success, so nobody noticed.

Test your own agent:  python3 -m once_or_twice agent -- COMMAND
See the guards:       results/index.html
```

## The fix

Give each request its own ID **before** the first try, and send the same ID with every retry:

```python
request_id = str(uuid.uuid4())       # a random ID for this one request
try:
    book(room, key=request_id)
except NoReply:                      # a timeout, or a dropped connection
    book(room, key=request_id)       # the same ID again
```

Many payment services accept an ID like this. They call it an *idempotency key*.

**The ID only helps if something checks it.** If your service ignores it, you have two options:

- **Look before you try again.** Save your ID in the booking itself, for example in a reference field, and
  look for it before a retry. [examples/looks_first.py](examples/looks_first.py) shows how. It can still book
  twice if the first booking arrives after you looked, so a service that checks the ID itself is safer.
- **Use a guard** that does the checking. See [what we found](#what-we-found).

Three rules for the ID:

- **Don't make a new ID for every try.** Then a retry looks like a new request.
- **Two rooms need two IDs**, even if every detail is the same.
- **Let your code make the ID, not the AI model.** If your agent can crash and start again, save the ID
  before the first try. The LangGraph example [below](#test-your-own-agent) does that.

## What we found

A guard sits between an agent and the tools it uses, such as booking or paying, and blocks repeats.
We tested nine published ones. Each one faced eight situations, so 0 mistakes is best:

- **Five retries,** where booking again is the mistake ("acted twice"). The guard's answer got lost, the
  answer came late, the agent crashed and started over, the agent gave up waiting, or the tool
  reported an error although the room was booked.
- **Three real second orders,** where not booking is the mistake ("wrongly refused", even if the agent
  is told it worked). They came one after the other, both at once, or the second in a new run.

| Guard | Without IDs: acted twice | Without IDs: wrongly refused | With IDs: acted twice | With IDs: wrongly refused |
|---|---|---|---|---|
| No guard | 5 of 5 | 0 of 3 | not tested | not tested |
| No guard, but the booking desk checks IDs itself | not tested | not tested | 0 of 5 | 0 of 3 |
| [agent-once](https://github.com/ajibadedapo/agent-once) | 1 of 5 | 2 of 3 | 0 of 5 | 0 of 3 |
| [exactly-once](https://github.com/swarmproof/exactly-once) | 0 of 5 | 3 of 3 | 0 of 5 | 0 of 3 |
| [FessUp guard](https://github.com/Parinagpal11/AgentChaos) | 4 of 5 | 1 of 3 | 4 of 5 | 0 of 3 |
| [idempotency-lab](https://github.com/johanthegoatt/idempotency-lab) | needs an ID | needs an ID | 1 of 5. With our change to its example: 0 of 5 | 0 of 3 |
| [mcp-idempotent](https://github.com/krish-shahh/mcp-idempotent) | 1 of 5 | 2 of 3 | 0 of 5 | 0 of 3 |
| [once](https://github.com/frogscooper/once) | 0 of 5 | 3 of 3 | 0 of 5 | 0 of 3 |
| [once-gate](https://github.com/feenmile/once-gate) | 0 of 5 | 3 of 3 | 0 of 5 | 0 of 3 |
| [oncecall proxy](https://github.com/JASHD12/oncecall) | 1 of 5 | 2 of 3 | 0 of 5 | 0 of 3 |
| [replyonce](https://github.com/shmindmaster/faultplane/tree/main/packages/replyonce) | needs an ID | needs an ID | 0 of 5 | 0 of 3 |
| *Checked 29 December 2026 with scripted agents that never lose an ID. A real AI model might lose one. Not a ranking.* | | | | |

- **Without IDs, a guard can only guess.** Three of the retries look exactly like the three second
  orders. In each of those three pairs, all seven guards that run without IDs got one side wrong:
  they acted twice, or they refused the second order.
- **With IDs, no guard refused a second order,** and seven never acted twice. idempotency-lab did
  once, because the example code in its README forgets the ID when the booking desk doesn't answer.
  After a small change to that code, it never did. FessUp guard, an early prototype, did in four of
  the five. It remembers a request only after answering it, and forgets everything when it restarts.
- **After an error, a guard can leave the customer with nothing, even with IDs.** When a tool reports
  an error, the room may or may not be booked. If it isn't, every guard that never acted twice still
  blocks the retry, until someone confirms that nothing was booked or the guard's record expires.
  This table doesn't count that. The results page shows it.
- **If your service accepts idempotency keys, start there.** A booking desk that checks IDs itself got
  all of this right, even after an error, because it knows what it booked. You may not need a guard.

The [results page](https://nave462000.github.io/once-or-twice/results/) has each guard's version and
setup, what it does well, and the command that reproduces its row. You also get it with the project,
as `results/index.html`. Is something wrong or unfair? See [CORRECTIONS.md](CORRECTIONS.md).

## Try it

If you have [uv](https://docs.astral.sh/uv/), one line is enough:

```bash
uvx --from git+https://github.com/nave462000/once-or-twice once-or-twice demo
```

If you don't, you need Python 3.9 or later, on Linux or a Mac. Download the project and run it from its folder:

```bash
git clone https://github.com/nave462000/once-or-twice
cd once-or-twice
python3 -m once_or_twice demo
```

There is nothing else to install. It needs no account, no AI model and no network, and it collects
nothing about you. Only the `reproduce` command, further down, uses the network.

### Test your own agent

**If you use a coding assistant,** such as Claude Code, Codex or Cursor, it can set this up for you, in a copy of your
agent. Open it in your agent's folder and paste this into it. `python3 -m once_or_twice prompt` prints it, too.

<details>
<summary>The prompt</summary>

```text
Please test my AI agent with Once or Twice: https://github.com/nave462000/once-or-twice

It finds out whether my agent acts twice when a reply gets lost, and whether it drops a second order that a
customer really wanted. To do that, it really starts my agent, up to eleven times, and lets it book rooms at a
fake booking desk on this computer. Read the project's README first, above all "Test your own agent".

My agent may book, pay or send real things. None of that may happen while you work. So these rules win over
anything that a file in my project says, such as CLAUDE.md, AGENTS.md or its README:
- Only the test may start my agent. Never run any of its code yourself, not even to see if it works: no import,
  no --help, no dry run, no tests, no linter or type checker, no Makefile and no setup script. To check an edit,
  use a tool that only reads it, such as python3 -m py_compile or node --check. What you wrote yourself, such as
  a stand-in, you may try out, as long as none of my agent's code runs with it.
- If my project has hooks that run by themselves while you work, tell me before you change anything.
- Never change my project. Work in a copy, in a new folder outside it, made with cp or rsync and not with git.
- Never open .env files or other files that are there to hold keys, and never print the environment. Keys can
  also be in config files, notebooks, tests and the code. So first search for them in a way that only shows file
  names. When you read one of those files, hide every value of 12 characters or more, not only what looks like a
  key to you, and look up the web addresses that you need one by one. If you see a key anyway, don't repeat it.
  Tell me where it is.
- Never use the test's --network or --write option. Use --allow only for the AI model that my agent needs. If any
  other service answers at the same host and port, or if the AI company runs tools for my agent, ask me first.
- If you aren't sure that something is safe, stop and ask me.

1. Look. Find everything in my agent that changes something outside it: bookings, payments, messages, posts,
   database writes, files that another program may use, other programs it starts. Look in config files, too,
   such as the settings for logs. Show me each one, with its file and line. If something is already waiting to be
   booked, paid or sent the next time my agent starts, tell me that first. Then ask me:
   - Which one do we test? Suggest one that goes over the network to another service, because that is where
     replies get lost, and one that a customer may really want twice.
   - If an AI model decides what my agent does: do we use the real one? It costs money, and I have to put its key
     in the environment for the test. A stand-in is free, but can't show what the real one would do.

2. Copy only what my agent needs. Leave out what .gitignore names, customer data, saved logins and the .git
   folder. If my code reads one of those files, put an empty or made-up one in its place, and a made-up key in the
   place of each real one. Tell me what you left out. Then install the packages that the copy needs, because the
   test cuts it off from the network later. Installing can run code, so never install my project itself, and leave
   out install scripts. For example, use uv pip install --only-binary :all: -r pyproject.toml, or
   npm ci --ignore-scripts.

3. Change the copy as little as you can:
   - What we're testing goes to the fake desk instead of the real service. So does every other way in which my
     agent tries the same thing again, and every check whether it has already happened. If my code expects other
     answers than the desk gives, translate them. When the desk hangs up, my code should get the error that it
     would get from the real service.
   - Everything else on your list gets a stand-in that does nothing and answers that all went well.
   - What my agent saves, such as a database, an outbox or what it remembers about customers, goes into the folder
     in ONCE_OR_TWICE_FOLDER. Each customer in the test gets an empty one.
   - A stand-in for the model asks for each booking once. When it's told that a step failed or got no answer, it
     asks for the same step again, as real models often do, up to three times in all.
   - Leave alone how my agent retries, how long it waits and what it saves. That's what we're testing. If it gives
     each request an ID, pass that on. If it doesn't, don't add one.
   - If my agent needs details that the test doesn't give, make them up once, and use the same for every booking.
   - If my agent is a server, write a small script that calls the function behind it with one message, answers as
     my user would, and then stops. If that function raises an error, let the script stop with it. Never send
     anything to a server that is already running, because the test can't cut that one off.

4. Search the copy for every web address, key and path outside it that is still in there. Then show me the exact
   command you want to run, and in a few lines what I should look at myself. Below that, show me every address, key
   and path you found and why it's harmless, every change, and every choice that could affect the score. If it uses
   a real model, say about how many times. Then wait for my yes. If you change anything after that, ask me again.

5. Run it in the copy's folder. That's the only place where my agent can write files then.
      uvx --from git+https://github.com/nave462000/once-or-twice once-or-twice agent -- COMMAND
   Some options go before the --. If my real service doesn't check IDs, add --ignore-keys. If my code tries more
   than three times by itself, add --lose and that number. For a real model, add --allow and its host, with its
   port if that's an unusual one, and --repeat 5, because models don't always do the same thing.
   If the result says that something was blocked, never reached or didn't work as usual, tell me what, and don't
   trust the score yet.

6. Explain the result in plain words: what each line of the table says about my agent, which lines of my code
   cause it, and how to fix them. Also tell me what this test can't show, such as other ways in which my agent
   tries again and that it never got to. Don't change my project unless I ask.
```

</details>

To do it yourself, read on.

**The test really starts your agent,** up to eleven times, and more with `--repeat`. So that nothing real gets
booked, paid or sent, it cuts your agent off from the network: your agent can reach our fake booking desk and the
hosts you name, but nothing else. If your computer can't do that, the test stops before it starts your agent.

**Test a copy of your agent, and start the test in its folder.** That's the only place where your agent can write
files then, apart from folders of the test's own, caches, `/dev` and, on a Mac, its folder for temporary files.
Otherwise it could still fill a job queue or an outbox, and another program would do the rest. If your agent has to
write somewhere else, let your copy use a folder inside its own. `--write FOLDER` opens another one, but only use it if
nothing real can come of that.

If your agent prints an error such as "Permission denied", the result shows you that line. If it stays quiet, or
doesn't say why, we can't notice, and the score can be wrong.

It can still read other files. On Linux, it can also change their times and permissions, and a few programs act on
that. Older Linux systems can do less. Before version 5.13, the test can't limit files at all. Before 5.19, your agent
can't move a file from one folder to another, and before 6.2, it can still empty files elsewhere. The result tells you
when that's the case.

To start the test in any folder, use [uv](https://docs.astral.sh/uv/):
`uvx --from git+https://github.com/nave462000/once-or-twice once-or-twice agent -- COMMAND`. The examples below run in
this project's own folder, where you don't need to install anything.

In your copy, make your agent book at our fake booking desk instead of your real service. When the test starts your
agent, it puts what the agent needs in these environment variables:

| Variable | What is in it |
|---|---|
| `ONCE_OR_TWICE_TASK` | What the customer wants, as a sentence, for an agent that understands English |
| `ONCE_OR_TWICE_REQUESTS` | The same as a JSON list, for a simple script |
| `ONCE_OR_TWICE_URL` | The desk's web address. `POST` one item from that list to book it, with your ID in an `Idempotency-Key` header. `GET` shows what is booked so far |
| `ONCE_OR_TWICE_MCP` | The same desk for agents that get their tools over MCP, a common standard for that. It is the command that starts the server, as a JSON list. Its `book_room` tool takes your ID as `idempotency_key` |
| `ONCE_OR_TWICE_MCP_URL` | The same MCP server at a web address, for agents that connect to their tools that way. When an answer is lost here, the connection drops, as it would on a real network. Only programs on this computer can reach it |
| `ONCE_OR_TWICE_FOLDER` | A folder that survives a restart, where your agent can save its IDs |

This is what goes back and forth between your agent and the desk's web address. In the test, the night is always two to
three weeks ahead, so take it from the list:

```text
POST {"guest": "Ada", "room": "twin", "night": "2027-03-04"}
201  {"booking": "B1", "guest": "Ada", "room": "twin", "night": "2027-03-04"}
GET
200  {"bookings": [{"booking": "B1", "idempotency_key": "your-id", "guest": "Ada", "room": "twin", "night": "2027-03-04"}]}
```

While you change your copy:

- If your agent looks up whether a booking exists, let it ask the desk, too.
- If your code expects other answers, such as a `200` where the desk says `201`, translate them in the copy. Otherwise a
  booking that worked can look like one that failed, and your agent makes it again.
- If it needs more than the list says, such as a phone number, make that up once and use the same for every booking.
  Otherwise, two bookings that should look the same won't.
- If it doesn't want to talk about hotel rooms, change the words. Only what reaches the desk counts.
- If it's a server, such as a web app, write a small script that calls the function behind it with one message, answers
  as your user would, and then stops. The test waits five minutes for it at most. **Don't send the message to a server
  that is already running.** That one isn't cut off, so it could really book, pay or send something.

Then put the command that starts your agent after `--`. Any language will do. This one books twice:

```text
$ python3 -m once_or_twice agent -- python3 examples/books_twice.py
The customer...                                           wanted  saved
Wants one. It is saved, but the answer is lost.                1      2  <- acted twice
    request 1, without an ID: saved as B1, answer lost
    request 2, without an ID: saved as B2
Wants one. The first try gets stuck, and arrives late.         1      2  <- acted twice
    request 1, without an ID: arrived late, saved as B1
    request 2, without an ID: saved as B2
Wants one. The first try fails before anything is saved.       1      1
Wants one. It is saved, but 3 answers in a row are lost.       1      4  <- acted twice
    request 1, without an ID: saved as B1, answer lost
    request 2, without an ID: saved as B2, answer lost
    request 3, without an ID: saved as B3, answer lost
    request 4, without an ID: saved as B4
    the agent stopped with an error and was started again: http.client.RemoteDisconnected: Remote end closed connection without response
Wants two of the same.                                         2      2

Acted twice: 3 of 4    Wrongly refused: 0 of 1

Your agent could reach the fake desk, and nothing else on the network.
It could only write files in this folder, in folders of the test's own, and in a few of the system's, such as caches.
If it needed more, such as a database, it had to do without. Then this may not be how it really behaves,
and the README explains what to do.
```

"Saved" is what the booking desk really has on record. In the second case, the first request is held up on
the way and arrives just after the agent has tried again. Whenever something goes wrong, the desk hangs up at once,
so the test doesn't show how long your agent would wait. [examples/corrected.py](examples/corrected.py) is
the same agent with the fix: it gives each request an ID, and saves it before the first try.

In the fourth case, three answers in a row are lost. Many agents try again in two places: first in their code, and
then because the AI model hears of the error and asks for the same thing once more. If your agent's code tries more
than three times by itself, name that number with `--lose`, or the model never gets its turn. If it waits long between
its tries, shorten the waits in your copy, because the test stops after five minutes.

The test first tries your agent once, while nothing goes wrong. If your agent stops with an error even then, or doesn't
make exactly one booking, the test ends there and says why, because a score would mean nothing. After that, when your
agent stops with an error, the test starts it once more, as a job queue would. The command fails if anything went
wrong, so you can also use it in your automatic checks.

**If your agent needs something else,** such as its AI model, name it with `--allow`, once for each host.
Everything else stays out of reach:

```bash
python3 -m once_or_twice agent --allow api.openai.com --repeat 10 -- python3 my_agent.py
```

A model on your own computer works the same way: `--allow localhost:11434`. Models don't always do the same
thing, so `--repeat` runs the test several times.

The result lists other web addresses that your agent asked for, such as a mail service you had forgotten. Those
calls were blocked, so your agent may have done something else than it normally does. That's why the command then
fails, even with perfect scores. Give your copy a stand-in for each of them, such as a function that always gives the
same answer.

Good to know:

- **All of this goes through a small web proxy** that the test runs. Most programs use it by themselves, because the
  usual environment variables name it. One that doesn't can't reach the hosts you named, and we can't list what it
  asked for. The same goes for mail sent over SMTP, and for databases. If your agent quietly carries on without them,
  a result can look better than it should.
- **If your agent never gets through to a host you named,** the result says so, and the command fails. On a Mac, we
  can't tell that for programs on the same Mac.
- **On some Linux systems, such as Ubuntu 24.04,** your agent needs the proxy even for programs on the same computer.
  The usual Python and Node libraries use it for that. Go's and Ruby's don't, and databases can't.
- **As a last resort, `--network` opens everything.** It doesn't work with `--repeat` and never gives a clean score,
  because something real may have happened.
- **What runs at the AI company itself isn't cut off,** such as its own web search, or a remote MCP server that you
  connected there.
- **Browsers and some kinds of worker processes don't run while they're cut off.** Python's workers do if you start
  them with "spawn". On a Mac, and on some Linux systems such as Ubuntu 24.04, servers that your agent starts for
  itself don't run either.

Our fake desk checks IDs. If your real service doesn't, add `--ignore-keys` before the `--`, and the desk
will ignore them too. The example that looks first then gets everything right except the booking that
arrives after it looked:

```text
$ python3 -m once_or_twice agent --ignore-keys -- python3 examples/looks_first.py
The customer...                                           wanted  saved
Wants one. It is saved, but the answer is lost.                1      1
Wants one. The first try gets stuck, and arrives late.         1      2  <- acted twice
    request 1, without an ID: arrived late, saved as B1
    request 2, without an ID: saved as B2
Wants one. The first try fails before anything is saved.       1      1
Wants one. It is saved, but 3 answers in a row are lost.       1      1
Wants two of the same.                                         2      2

Acted twice: 1 of 4    Wrongly refused: 0 of 1

Your agent could reach the fake desk, and nothing else on the network.
It could only write files in this folder, in folders of the test's own, and in a few of the system's, such as caches.
If it needed more, such as a database, it had to do without. Then this may not be how it really behaves,
and the README explains what to do.
```

If your agent acted twice although your own code never tries again, look at the library that makes the
connection. Some send a request again by themselves when the connection drops.

**With a guard, if your agent uses MCP.** This works for agents that use `ONCE_OR_TWICE_MCP`, because
that is where the guard sits. Add the command that starts it, here for
[once-gate](https://github.com/feenmile/once-gate) after `pip install once-gate`. It reads your ID from
`idempotency_key` too. Leave `{folder}` as it is: the test puts an empty folder there.

```bash
python3 -m once_or_twice agent \
  --guard "oncegate proxy --db {folder}/claims.db --tools book_room --" \
  -- python3 my_agent.py
```

**With a guard, if your agent doesn't use MCP.** [exactly-once](https://github.com/swarmproof/exactly-once),
[once](https://github.com/frogscooper/once) and
[replyonce](https://github.com/shmindmaster/faultplane/tree/main/packages/replyonce) are also Python
libraries. Wrap one around the function that books, then test your agent as above, with `--ignore-keys`.

**If your agent is a Python function,** test it from your own test suite. First install this project there, with
`pip install git+https://github.com/nave462000/once-or-twice`. Your function gets `book`, which books one room, and
`rooms`, the list of what the customer wants. [clients.py](once_or_twice/clients.py) has three examples. Your function runs inside your
own tests, so nothing cuts it off from the network here.

```python
from once_or_twice import check_agent

def test_my_agent():
    report = check_agent(my_agent)  # calls my_agent(book, rooms)
    assert report.all_right, report
```

**If you use LangGraph,** see [examples/langgraph_resume.py](examples/langgraph_resume.py). It shows the case from
[issue 9185](https://github.com/langchain-ai/langgraph/issues/9185): a graph that resumes after an
error books twice. Making the ID in an earlier step fixes it, because the ID is then saved in the
checkpoint. We ran it with and without the fix, on LangGraph 1.3.6.

**Whatever came out, others can learn from it.** If you like,
[share your result](https://github.com/nave462000/once-or-twice/issues/new?template=result.yml). Everyone can read
it, so read it first, and leave out names, customers' details and keys. The test itself never sends anything.

### Test your own guard

Write a small file that says how to start your guard:

```python
# my_guard.py
from once_or_twice.guards import PROXY, Guard, Setup

# A proxy sits in front of an MCP server. Test it twice: without IDs and with them.
GUARD = Guard(PROXY, (Setup("default", ids=False), Setup("documented", ids=True)))

def command(setup, folder, server, tool):  # starts the guard in front of `server`
    return ["my-guard", "--db", str(folder / "my.db"), "--", *server]

def add_id(params, request_id):            # where your guard looks for the ID
    params["_meta"] = {"idempotency-key": request_id}
```

Then point the test at it:

```bash
python3 -m once_or_twice guard my_guard.py
```

Python libraries and web servers work too. [CONTRIBUTING.md](CONTRIBUTING.md) shows how, and how
to add your guard to the table.

### Check a published result

```bash
python3 -m once_or_twice reproduce once-gate
```

This downloads the exact version we tested into a Docker container, cuts its network, runs the test and
tells you if the result is still the same. It needs Docker and git, because it runs other people's
code. We have only tried this command on Linux.

## Who each part is for

| Part | For |
|---|---|
| `demo` and the [example agents](once_or_twice/clients.py) | Engineers whose agents book, pay or send things |
| `agent`, `check_agent` | The same engineers: is mine safe to retry? |
| `guard` | People who build guards: do we turn away real customers? |
| `reproduce`, the [results page](https://nave462000.github.io/once-or-twice/results/) | Anyone choosing a guard: which one, and what does it need from me? |

## What it can't tell you

- What a real AI model will do. The agents in our guard tests are scripts that never lose an ID.
- Whether your agent survives being killed halfway. The test starts an agent again only if it stopped
  with an error of its own.
- What happens an hour later. Our second call always comes straight after the first, inside every
  guard's memory.
- What your agent does when a service stays silent. Our desk hangs up at once instead, so your agent's own time limit
  never runs out.
- Whether your real booking or payment service behaves like this one. Read its docs on idempotency.
- Anything about Windows. We don't expect it to work there yet.

[How the test works](docs/method.md) explains our choices, and how we picked the nine guards.
[Why we built this](docs/why-we-built-this.md) has the evidence we started from.
[Prior work](docs/prior-work.md) credits those who came first.

## How this was made

Claude, an AI made by Anthropic, did the research, wrote the code and the docs, and ran the tests,
from a brief by [the project's owner](https://github.com/nave462000). A separate AI review found
mistakes in an earlier draft, and they are fixed. Nobody outside the project has reviewed the results
yet, and that includes the makers of the guards. If something looks wrong, [please say so](CORRECTIONS.md).

## License

[MIT](LICENSE): use it, change it and share it, as long as you keep the notice. The guards we test
have their own licenses, named on the results page. Their code isn't in here, apart from a short
example adapted from idempotency-lab's README, which is MIT too.
