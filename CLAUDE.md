# CLAUDE.md

Use @AGENTS.md as the source of truth for contribution workflow, checks, and Bot API codegen rules in this repository.

## rtk

Shell commands run under the `rtk` proxy (token-filtered output). Use these forms —
they are the ones verified against this project's toolchain:

| Task | Command |
|---|---|
| Tests | `rtk test uv run pytest tests -q` |
| Lint | `rtk proxy uv run ruff check --show-fixes --preview aiogram examples benchmarks differential` |
| Format | `rtk proxy uv run ruff format aiogram tests scripts examples benchmarks differential` |
| Types | `rtk proxy make lint` (runs both mypy passes exactly as CI) |
| Workflow lint | `rtk proxy make lint-workflows` |
| git / gh | `rtk git <sub>` / `rtk gh <sub>` |
| anything else | `rtk proxy <cmd>` (unfiltered but tracked) |

- **Never use `rtk pytest`.** It reports `No tests collected` on this suite even when
  tests fail — it masks failures. Always go through `rtk test uv run pytest …`, which
  keeps the project's `uv` environment and reports failures correctly. It is denied in
  `.claude/settings.json`.
- **Don't use bare `rtk ruff` / `rtk mypy`.** They look the tool up on `PATH`, not in the
  `uv` venv: `rtk ruff` fails with "Failed to run ruff", and `rtk mypy aiogram` printed
  "No issues found" for an error that `make lint` (strict, project config) reports.
- The rtk hook rewrites `cat a b c` and `… | grep pat` into its own read/grep commands. A multi-file `cat` then
  fails (`read: not a valid identifier`), and any `<cmd> | grep pat` (`unzip -l x.whl`, `/usr/bin/time …`) greps
  the whole repository instead of the command's output. Use the
  Read tool, or `rtk proxy` on each stage of the pipe, e.g. for the wheel check:
  `rtk proxy unzip -l dist/*.whl > out.txt; rtk proxy awk '/registry.toml/' out.txt`.
- `rtk mypy` truncates the error text after `file:line: error:`. When you need the full
  message, rerun as `rtk proxy uv run mypy aiogram`.
- rtk's `cat` of a Python file collapses blank lines and can drop docstring lines (F-06: a docstring looked
  unterminated). Read source with the Read tool, or `rtk proxy sed -n`, before you judge its syntax.
- `rtk test`/`rtk err` accept a full command, so `uv run …` stays intact — which is what
  AGENTS.md mandates.
- `rtk git push` can print nothing for a push that pushed nothing, for example when the branch
  tracks `origin/dev-3.x`. Create branches with `git switch --no-track -c <b> origin/dev-3.x`,
  and after every push check that `git rev-parse origin/<b>` equals `git rev-parse HEAD`.
- rtk mangles a plain `grep` inside a pipeline: with `\|` in the pattern, or when another command follows
  after `;` (`git status --short | grep -v '^A ' ; …` becomes a search of the whole repository for `^A `).
  Always write `grep -E` in a pipeline, or wrap the whole pipeline in `rtk proxy bash -c "…"`.
- Right after a successful `git merge`, `rtk git log --oneline` and `rtk git status -sb` showed the pre-merge head
  (C-07), as if no merge had happened. Read the head with `rtk proxy git log` / `rtk proxy git rev-parse HEAD`.

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
