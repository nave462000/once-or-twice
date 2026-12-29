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
| | | Nothing yet | |
