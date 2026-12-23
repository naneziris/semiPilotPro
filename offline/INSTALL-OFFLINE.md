# Installing semiPilot, OpenSpec and the FDE kit without GitHub

Everything needed is in this zip. Nothing is downloaded from GitHub, PyPI or npm.

| Folder | What | Version |
|---|---|---|
| `semipilot/wheels/` | semiPilot and the Python packages it needs (PyYAML, jsonschema), for macOS (Apple silicon and Intel), Windows and Linux, Python 3.10 to 3.15 | {version} |
| `semipilot/semipilot-{version}.tar.gz` | semiPilot's source, with its docs (`docs/`) | {version} |
| `openspec/` | OpenSpec with the packages it needs, and an `openspec` command (`openspec.cmd` on Windows) | {openspec} |
| `fde-kit/` | the FDE kit: `AGENTS.md`, the discovery-interview and problem-statement skills, its quickstart | {version} |

## What the computer needs

- **Python 3.10 to 3.15** (`python3 --version`; on Windows `py --version`)
- **Node.js 22.20 or newer** (`node --version`). OpenSpec does not run on older versions.
- **git**, and **Claude Code** (or GitHub Copilot CLI) signed in. Claude Code still needs its own internet access to work.
- For merge-request features (`semipilot review-mr`, opening requests): `gh` or `glab`, signed in to your company's forge.

## 1. semiPilot (once per computer)

Unzip somewhere permanent first, for example `~/tools/fde-offline/` (Windows: `%USERPROFILE%\tools\fde-offline\`).

macOS / Linux, with pipx (recommended: it keeps semiPilot's packages apart from everything else):

```bash
cd ~/tools/fde-offline
pipx install semipilot --pip-args="--no-index --find-links=$PWD/semipilot/wheels"
```

Without pipx:

```bash
python3 -m pip install --user --no-index --find-links semipilot/wheels semipilot
```

Windows (PowerShell):

```powershell
cd $env:USERPROFILE\tools\fde-offline
py -m pip install --user --no-index --find-links semipilot\wheels semipilot
```

**Check:** in a new terminal, `semipilot --version` says `semipilot {version}`. If the command is not found, pip's script folder is not on
your PATH: `python3 -m pipx ensurepath` (or add the folder pip names in its warning).

## 2. OpenSpec (once per computer)

Put the `openspec` folder on your PATH:

```bash
# macOS (zsh) / Linux (bash: ~/.bashrc)
echo 'export PATH="$HOME/tools/fde-offline/openspec:$PATH"' >> ~/.zshrc
```

Windows: Settings → System → About → Advanced system settings → Environment Variables → your user's `Path` → New →
`%USERPROFILE%\tools\fde-offline\openspec`.

**Check:** in a new terminal, `openspec --version` says `{openspec}`.

Cannot change PATH? Set the full path in each project's `.semipilot/config.yaml` instead (after step 3):

```yaml
openspec:
  command: /Users/you/tools/fde-offline/openspec/openspec      # Windows: C:\Users\you\tools\fde-offline\openspec\openspec.cmd
```

## 3. Each project

From the project's root:

```bash
cp -R ~/tools/fde-offline/fde-kit/. .                         # the kit, including the hidden .claude folder
semipilot init --harness claude                                # or --harness copilot
openspec init --tools claude,github-copilot --scope project    # /openspec-explore and /openspec-propose
semipilot doctor
git add -A && git commit -m "chore: FDE kit, semiPilot and OpenSpec"
```

Windows: `Copy-Item -Recurse -Force $env:USERPROFILE\tools\fde-offline\fde-kit\* .` and also copy the hidden `.claude` folder
(`Copy-Item -Recurse -Force $env:USERPROFILE\tools\fde-offline\fde-kit\.claude .`).

`semipilot init` keeps an `AGENTS.md` that exists, adds the `semipilot`, `semipilot-review`, spec-critic and knowledge skills,
the guard hooks, and a `context:` in `openspec/config.yaml` that sends OpenSpec to the problem statement and the journey.
`semipilot doctor` lists what is still missing; `checks configured` is expected in a new project until you set its commands.

Start Claude Code in the project and type `/`: the kit's skills, `/openspec-*` and `/semipilot` should be listed.

## 4. The flow

1. `/discovery-interview`, then `/problem-statement` → `docs/problem-statement.md`, confirmed by the client.
2. How people will move through the product → `docs/product/journey.md`.
3. Per feature: `/openspec-explore <idea>`, `/openspec-propose <name>` (read and correct the files), then `/semipilot <name>`:
   a critic reads it, you approve, semiPilot builds it and opens the request.
4. Small, clear fixes: `/semipilot <what>` directly.
5. Any open merge request: `/semipilot-review <url>` (it asks which model).

The kit's `QUICKSTART.md` walks through a first project end to end; this file replaces its install step (step 2).

## Updating later

**Only semiPilot, with one script:** put the unzipped GitHub download (`semiPilotPro-main`, or `semipilot/semipilot-{version}.tar.gz` of this
package, unpacked) next to your project and run `python3 ../semiPilotPro-main/update.py` in the project. Details: `docs/upgrading.md` in that
folder. The steps below replace the whole package, OpenSpec included.

Get the newer `fde-offline-<version>.zip` onto the computer. Finish or stop a build that is running.

1. **Replace the folder**, so the PATH from step 2 stays right:

   ```bash
   mv ~/tools/fde-offline ~/tools/fde-offline-old
   unzip ~/Downloads/fde-offline-{version}.zip -d ~/tools
   ```

2. **Install semiPilot again** from the new wheels:

   ```bash
   cd ~/tools/fde-offline
   pipx uninstall semipilot
   pipx install semipilot --pip-args="--no-index --find-links=$PWD/semipilot/wheels"
   ```

   Without pipx: `python3 -m pip install --user --upgrade --no-index --find-links semipilot/wheels semipilot`
   (Windows: `py -m pip install --user --upgrade --no-index --find-links semipilot\wheels semipilot`).

3. **In each project**, on an up-to-date main branch:

   ```bash
   semipilot init --harness claude      # or copilot: the skills and OpenSpec's semipilot schema
   git add -A && git commit -m "chore: semiPilot {version}"
   ```

   Do not copy `fde-kit/` over a project again: it would replace your `AGENTS.md`.

4. **Check**: `semipilot --version` says `{version}`, `semipilot doctor` has no complaint about versions. Start Claude Code again. Then
   delete `~/tools/fde-offline-old`.

## Licences

semiPilot and the kit: MIT. The packages bundled so it works without a network keep their own licences: OpenSpec (MIT,
`openspec/openspec-{openspec}/node_modules/@fission-ai/openspec/LICENSE`), PyYAML (MIT), jsonschema and its dependencies (MIT and
other permissive licences), inside their wheels.
