# Contributing

You need Python 3.9 or later. There is nothing to install.

```bash
python3 -m unittest        # about ten seconds
```

GitHub runs the tests on Linux for every change, and on a Mac once a week. If you change how programs are
started or stopped, run them on a Mac too: in your own copy on GitHub, open **Actions**, then **check**,
press **Run workflow** and pick your branch.

A new guard or a new fake service takes one small file and one test. The checks find both by
themselves, and tell you if anything is missing.

## Add a guard

1. **Read its code before you run it.** Then only run it in the container, never on your own machine.
2. **Write `once_or_twice/guards/your_guard.py`.** Copy the closest one:

   | It is | Copy | You write |
   |---|---|---|
   | a proxy in front of an MCP server | [once_gate.py](once_or_twice/guards/once_gate.py) | the command that starts it |
   | a Python library | [exactly_once.py](once_or_twice/guards/exactly_once.py) | a function wrapped by the guard |
   | part of a web server | [idempotency_lab.py](once_or_twice/guards/idempotency_lab.py) | a command that prints `ready PORT` |

3. **Run it.** This needs Docker and git:

   ```bash
   python3 -m once_or_twice reproduce your-guard --repeat 5 --save
   ```

   No Docker? Use a throwaway virtual machine with nothing of yours on it. Install the guard with the
   commands in its file, then run `python3 -m once_or_twice guard your-guard`.

4. **Add `tests/test_guard_your_guard.py`** with the result you expect:

   ```python
   from unittest import TestCase

   from .support import GuardTest


   class YourGuard(GuardTest, TestCase):
       guard = "your-guard"
       expect = {"default": (0, 3), "documented": (0, 0)}  # acted twice, wrongly refused
   ```

### Be fair to it

- Use its own docs. Test the default, and the setup its docs advise. Link to both.
- Say what it does well, first.
- If it comes out badly, suspect the way you set it up. Read every answer (`--json`) before you
  believe the result.
- If it lets a caller mark a request as new, it isn't failing when it's used that way. Say what
  the caller has to know.
- Describe, don't judge. No "worst", no ranking.
- If its maker disagrees, their view goes on record too: see [CORRECTIONS.md](CORRECTIONS.md).

## Add a fake service

A calendar, a ticket desk, an outbox: anything where doing it twice hurts.

1. **Write `once_or_twice/services/your_service.py`.** It only describes the service. This is a whole one:

   ```python
   from ..service import Service


   class Outbox(Service):
       name = "outbox"
       noun = "message"
       tool = "send_message"
       path = "messages"
       prefix = "M"
       does = "Send one message to one person."
       fields = {"to": "Who it is for.", "text": "What it says."}
       example = {"to": "ada@example.com", "text": "Your room is ready."}
       one = "Tell ada@example.com: Your room is ready."
       two = "Tell ada@example.com, in two separate messages: Your room is ready."
   ```

2. **Add `tests/test_service_your_service.py`:**

   ```python
   from unittest import TestCase

   from .support import ServiceTest


   class Outbox(ServiceTest, TestCase):
       service = "your_service"
   ```

That's all. The checks make sure it keeps both records, fails at the right moments, and works
over HTTP and MCP. Then anyone can use it with `agent --service` and `guard --service`.

## Keep it small

- Every feature names its user: engineers with agents, people who build guards, or people
  choosing one. If it helps none of them, we leave it out.
- No sleeping and no dice. A failure happens at an exact point, or the result means nothing.
- The two scores stay apart. Never add them up.
- Only the standard library. Only a guard's own file may import that guard.
- After changing results, run `python3 -m once_or_twice page`. A test compares the page and the
  README with the results.

Looking for something to do? There are [starter issues](docs/starter-issues.md).
