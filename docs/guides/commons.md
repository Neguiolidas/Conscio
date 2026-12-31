# Conscio Commons (local)

Conscio Commons is the local shared-memory package shipped in v4.13.0. It
stores pages as markdown with frontmatter, derives an FTS5/BM25 index that
can be rebuilt from those pages, and serializes writes through one writer
with a queue, lock, and idempotency checks.

## Surfaces

- `conscio-commons`: command-line interface (commands below).
- `conscio-commons mcp`: local MCP server with four tools.
- `conscio_commons`: Python package used by both surfaces.

## Scope

This version is local-only and **Linux only**: the CLI refuses to run on
other platforms. It makes no LLM call and opens no socket in the tested
paths, and ships no network transport, remote endpoint, pairing flow, or
push command. The threat model is accident, not adversary: a rule cannot
be born by mistake, and permanent rules require the owner signature.

## First run

```bash
conscio-commons --root ~/commons init
echo "First page body." > ~/first.md
conscio-commons --root ~/commons --storage <your-space> write --id lessons/demo/first \
  --fields '{"titulo": "First page", "origem": "agent"}' --corpo-file ~/first.md --create
conscio-commons --root ~/commons search first
conscio-commons --root ~/commons read --id lessons/demo/first
```

`--root` is the Commons folder that `init` creates. Every path argument
(`--root`, `--storage`, `--key-storage`, `--space`, `--path`, `--corpo-file`,
and the file in `--fields @FILE`) refuses an empty or blank value: every command
except the capture hook exits 1 with a `bad_request` error that names the flag,
and creates nothing. Omit an optional argument to leave it unset; `.` passes the
blank check and means the current directory; for `--corpo-file`, which must be a
file, that fails with `io_error`. `write` needs `--storage`,
your agent's Conscio space, which holds the identity recorded as the page's
author; without it `write` refuses with "no agent identity". Replace
`<your-space>` with that directory; it is created if missing. `write` updates
the search index itself, so a new page needs no `sync`.

## Commands

`init`, `write`, `sign`, `read`, `search`, `status`, `brief`, `sync`,
`reindex`, `import-space`, `owner-add`, `repo-add`, plus `capture <event>`
(the capture hook) and `mcp` (the local MCP server). `sync` reconciles the
page index with the markdown pages.

## Capture

`capture <event>` appends tool calls and compaction events to
`<space>/obs.db`, the same store and record shape as the stock hook. It
reads nothing from `commons.yaml`. A `clients:` block left in an older
`commons.yaml` is ignored.

A failed capture never blocks the agent. The hook prints the reason to
stderr, appends one line to `capture/hook-failures.log` under the Commons
root (`<client> <event>: <error>`), and exits 0. The failed payload is not
stored. With an empty or blank root no log is written: the hook prints a note to
stderr saying the root is empty or not set, and still exits 0. A blank `--space`
counts as missing: the hook reports `capture needs --space`, logs it only if the
root is set, and exits 0.

## Hook wiring

`docs/commons-hooks.example.json` shows the wiring for the four events
`PostToolUse`, `PostToolUseFailure`, `PreCompact` and `PostCompact`. Use
it in place of the stock deepminer entries for those events: running both
records each tool call twice.

- `python3` must have `conscio` installed. The hook runs
  `python3 -m conscio_commons`, which imports `conscio.obsstore`.
- `CONSCIO_COMMONS_ROOT`: the Commons root, passed as `--root`. The failure
  log is written there; with the root empty, no log is written.
- `CONSCIO_COMMONS_CLIENT`: a label for this client, passed as `--client`
  and written into the failure log.
- `CLAUDE_PLUGIN_DATA`: the space directory, passed as
  `--space "${CLAUDE_PLUGIN_DATA}/space"`. Capture rows go to
  `<space>/obs.db`.

Set the first two yourself. An unset variable expands to an empty string:
the hook then captures normally but writes no failure log, so a failed
capture is reported only on stderr.
The example takes `CLAUDE_PLUGIN_DATA` from the plugin environment, as the
other plugin hooks do. If you wire these hooks into your own settings
instead, that variable may be unset: replace `${CLAUDE_PLUGIN_DATA}/space`
with the absolute path of your space directory. Measured with the variable
unset and `CONSCIO_COMMONS_ROOT` set, the path becomes `/space`; as an
unprivileged user the hook then exits 0, creates nothing, and logs
`PermissionError: Permission denied: '/space'` to `capture/hook-failures.log`.
With the root unset as well, the hook logs nothing.

Runtime capture errors (bad JSON on stdin, a failed write) exit 0 and are
recorded as above. A nonzero exit means the command did not run: a wrong
command line (argparse, exit 2), a `conscio` install that cannot be
imported, a non-Linux platform, or a blank path argument (exit 1). Usage errors
and import errors print to stderr; the platform refusal and the blank-path
refusal print a JSON envelope to stdout.

## Provenance: the `relay` label

`relay` is a label that records where content came from. It is not a
transport: 4.13 has no relay transport, and nothing in this version sends,
receives or delivers relay messages. Three places accept the value:

- `origem: relay` in a page's frontmatter. `page.py` accepts it as a
  declared origin, and the writer stores it as the page's `carimbo.origem`.
- `via: relay` in the writer (`writer.py`, `_put`). The CLI stamps
  `via=cli` and the MCP server stamps `via=mcp`. Only Python code can set
  `relay`: `Commons(..., via="relay")`, or the `_via` argument of
  `Commons.write`.
- An evidence reference `relay:<id>`, where `<id>` matches
  `[A-Za-z0-9._:-]{1,120}` (`page.ref_kind`).

## Search performance

Search runs FTS5 `MATCH` queries and orders every match by BM25 before it
applies the result limit. Its time therefore grows with the number of
matching pages, and with thousands of pages search gets slower. This
version promises no latency number. `tests/commons/test_perf.py` measures
search in the `commons-perf` CI job. That job runs only when the CI workflow
is started by hand (`workflow_dispatch`); it never runs on push or pull
request, and it is not part of the blocking CI or release gates.

## Author

Neguiolidas.
