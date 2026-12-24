# semiPilot Office

Watch semiPilot's agents work. Every agent is a small character at a desk. The one that is working types, and its bubble says on what;
the others sleep or drink coffee. When semiPilot needs you, everybody waves.

- **Live**: it looks once a second while you can see it.
- **No tokens**: it reads the files semiPilot writes anyway. It calls no model, runs no semiPilot command and changes nothing.
- **It cannot disturb a build**: close it, or uninstall it, and the build goes on.

## Install

```bash
cd vscode
npm run package                                        # makes semipilot-office.vsix (Node 20+; fetches Microsoft's vsce)
code --install-extension semipilot-office.vsix
```

No `code` command? In VS Code: Extensions, the `…` menu, *Install from VSIX…*. Then *Developer: Reload Window*. To update, do the same
again.

## Use

Click the round face in the activity bar, or run a command (`Cmd+Shift+P`):

| Command | |
|---|---|
| `semiPilot: Show the Office` | in the side bar; drag it to the panel or the other side bar if you like |
| `semiPilot: Open the Office in a Tab` | larger, beside your code |
| `semiPilot: Office: Start or Stop the Demo` | a pretend build of about 75 seconds, to see everybody |

It opens by itself when a build starts, and leaves the cursor where it is. Setting: `semipilotOffice.openWhenABuildStarts`.

## Who is who

| Character | semiPilot's agent |
|---|---|
| Scout | scoper: reads the project |
| Writer | drafter: writes the specs |
| Critic | reviews the specs |
| Planner | plans a change |
| Plan critic | the two critics of a plan |
| Tester | writes and repairs the tests |
| Builder | writes the code; also light builds |
| Reviewer | reviews the code |
| Checks | no agent: your own lint, tests and build |

## Limits

- **Builds started in the chat** (`/semipilot`). One started in a terminal does not write what runs now; you see its changes, shown as paused.
- **Steps, not tools.** An agent that thinks for four minutes types for four minutes. semiPilot hears from it when it is done.
- One request at the desks: the one that needs you, else the one that works. Others in this window, and the second copies semiPilot made of a
  project, are listed under *Beside this*.

## For contributors

Plain JavaScript, no dependencies, no build step. `status.js` reads the files, `extension.js` talks to VS Code, `media/` draws.
`npm test` runs the tests; one fails when semiPilot gets an agent that has no desk.
