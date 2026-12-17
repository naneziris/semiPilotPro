# In the chat

`/semipilot` in Claude Code is the whole of semiPilot: you never need a terminal.

```
You: /semipilot invite-only sign-in, with a password reset
AI:  I'm reading the project. I'll ask if something is unclear.

     Question 1 of 2: someone asks to reset a password, but that address has no account. What should the page say?
       ▸ The same message as always (suggested)      Strangers can't find out who has an account.
         There is no account with this address       Clearer for your family, but it shows who is a member.

AI:  You'll get: a login page, invitations that you send, a password reset by email …
     Please check: signing out doesn't work while the database is down.
     What you need to do now: nothing.
     How big: 9 tasks, high risk because it guards every page.
       ▸ Build it      Change something      Show the tasks

     Claude Code: Allow `semipilot chat approve "Invite-only sign-in"`?      ← the real approval
       ▸ Yes
AI:  It's building. You can close this; your computer tells you when it's done or needs you.
     …
AI:  Sign-in is built, and all checks pass. Look at these first: …
```

You can ask anything meanwhile, also "how is it going?". `/semipilot` alone says where things stand, after a restart too.

## What to know

- **Two confirmations.** *Build it* is your answer to the proposal. The permission prompt after it comes from Claude Code itself, so no agent can
  approve in your name ([protect.md](protect.md#approving-is-yours)). Pick *Yes*. There is no point in "don't ask again": it asks every time.
- **The build is a process of its own.** Closing the chat or the window does not stop it. Shutting the computer down does; `/semipilot` continues.
- **Leave the project folder alone while it builds.** It works in the same folder and on its own branch.
- **The chat costs usage too.** Every question is a turn. It does not watch the build: it sleeps until semiPilot has something to say.
  A new chat for every feature keeps that small.

## A line that shows what it is doing

Claude Code in a terminal can show the running step at the bottom, at no cost. Put this into `.claude/settings.local.json`:

```json
{ "statusLine": { "type": "command", "command": "semipilot chat line", "refreshInterval": 5 } }
```

```
semiPilot: 3 of 9 tasks · writing the code · 40s
```

It replaces a status line of your own. Without it: ask "how is it going?".

## How it works

`semipilot chat start` starts the process and returns. `semipilot chat wait` runs in the background and ends when there is a question or a
result, and that wakes the chat. Answers go back with `semipilot chat answer` and `semipilot chat approve`. Every command prints one JSON
object, so any agent that can run commands can do the same. The files are in `.semipilot/runs/chat/`; `worker.log` is everything the process
said.
