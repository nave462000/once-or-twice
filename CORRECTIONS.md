# Corrections

We test other people's work, so we need to be easy to correct.

## If a result looks wrong

Open an issue with the guard's name, the row, and what you think it should be. If you made the
guard, say so. You don't need to prove anything: a pointer to your docs is enough to start.

We will then:

1. Run the row again and show you every answer the agent got. They are all in
   [results/results.json](results/results.json).
2. Fix the row, the setup or the wording if you are right. If we still disagree, we put your view
   next to the row.
3. Write it down below, with the date and what changed. Nothing is ever quietly edited.

Made a new version? Change the version in the guard's file and run
`python3 -m once_or_twice reproduce NAME --repeat 5 --save`.

## Log

| Date | Row | What changed | Who asked |
|---|---|---|---|
| 30 December 2026 | None. It's about the test for your own agent | From the first public version, on 29 December, this test started your agent without keeping it away from its real services, and the README didn't say so. We tried it with made-up services. An agent that still booked at its real service made a real booking, or two if it stopped with an error. One that was ready except for a single real email sent four of them, and the test said that everything was fine. Since [pull request 8](https://github.com/nave462000/once-or-twice/pull/8) the README warns about it, and since [pull request 7](https://github.com/nave462000/once-or-twice/pull/7) the test cuts your agent off from the network | We found it ourselves |
