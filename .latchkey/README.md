# Latchkey CI on core: how people and agents work with it

| File | What it is |
|---|---|
| `.latchkey/workflows/ci.yml` | The workflow Latchkey CI runs for core: 50 jobs for a full run. |
| `.claude/skills/latchkey-cli/SKILL.md` | The Latchkey CLI's own reference for agents, as shipped with CLI 0.24.0: every command, its exit codes, its machine output and the limits. |
| `.latchkey/README.md` | This file: the short form of the process on this repository. |

## What runs, and when

- A full run is the 50 jobs of `ci.yml`. Once this repository is connected to a Latchkey workspace, every merge queue group, every push to `dev` and every push of a branch that has the file is a full run.
- During the pilot the checks are advisory. Core's CI Summary lists them by the App's name, `latchkey-app`, and does not count them. A failed Latchkey run shows on GitHub as a neutral check titled `Advisory: failed`, which blocks no merge.
- When a run ends, its checks appear on the commit: `Latchkey`, `Latchkey / plan`, `Latchkey / tests` (always skipped), and `Latchkey / ci.yml / <job>` for the first 20 jobs. The Runs page of the Latchkey dashboard lists all 50.
- A commit without the file runs nothing and still gets three Latchkey checks.
- Core's GitHub Actions workflows, required checks and branch protection stay as they are.

## For an agent

Read `.claude/skills/latchkey-cli/SKILL.md` before the first command. The short form:

1. **Set up once.** `npm install -g @latchkeydev/cli` (Node 20.18.1 or newer; the scope matters). Give the agent its key in `LATCHKEY_TOKEN`, never in a file of this repository. An owner or admin makes keys in the dashboard under Settings, API keys and agents. A key with only "Allow reading CLI job status and logs" can read. The CLI runner access can also run commands on Latchkey runners, on the workspace's minutes.
2. **After a push, read the run.**

   ```bash
   latchkey wait --pr <number> --repository OmniNode-ai/omnibase_core --output json
   latchkey workflows list --repository OmniNode-ai/omnibase_core --commit <full sha>
   latchkey logs <job id>
   latchkey status <job id>
   ```

3. **When a job fails, read its log first.** An empty `failure_reason` means the command itself failed, and its log says why. A reason Latchkey wrote, such as a runner that never came, is not the change's fault; the skill's section "When a job fails" says which ones can be tried again.
4. **Run again only what did not pass.**

   ```bash
   latchkey workflows rerun lkrun-... --repository OmniNode-ai/omnibase_core
   ```

   It needs a key made with "Allow re-running and cancelling Latchkey CI runs", and the run's current attempt must have finished.
5. **Check something on a clean Linux runner before a push,** when that is cheaper than a full run: `latchkey run '<the command ci.yml runs for that check>'`. The command runs at the root of the packed working tree and the exit code is the verdict.
6. **After editing the workflow file,** `latchkey validate .latchkey/workflows/ci.yml` compiles it as Latchkey would and starts nothing. `latchkey preflight --workflow .latchkey/workflows/ci.yml --repository OmniNode-ai/omnibase_core --batch <name> --batch-budget <dollars>` runs its jobs on the working tree before a commit. A preflight is handed no secret and no clone credential, so a job that needs one is reported not run. Do not run a preflight before every pull request: the pull request's own run checks the change.
7. **A limit is not a fault to work around.** When Latchkey refuses or stops a job at a limit (the workspace's minutes, a spend limit, its plan, a batch budget), stop starting work, tell a person which limit it is, and do not retry. The workspace runs 80 jobs at once and the rest wait. It starts at most 500 workflow jobs in a clock hour, ten full runs of this file.
8. **Exit codes are the verdict.** `latchkey run`, `latchkey wait` and `latchkey preflight` exit 0 only on a pass. With `--output json`, parse standard output and read the exit code apart from it.

## Agents on MCP

An agent connected to Latchkey's MCP server rather than a shell has tools that mirror the CLI. The skill's section "MCP alternative" lists them.

## Self-heal

Self-heal is off for the pilot's workspace. With it on, Latchkey can run a failed step again; the skill's section "Self-heal in the log stream" says what a log then holds. An owner or admin turns it on or off in the dashboard under Settings, Self-healing.

While it is off, `latchkey watch` and the MCP tool `list_failed_runs` report no new failures, because they list only what self-heal recorded. Read a failed run with `latchkey wait` and `latchkey logs`.
