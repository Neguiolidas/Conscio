# Conscio Commons (local)

Conscio Commons is the local shared-memory package prepared for v4.13.0,
not yet released. It stores pages as markdown with frontmatter, derives
an FTS5/BM25 index that can be rebuilt from those pages, and serializes
writes through one writer with a queue, lock, and idempotency checks.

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

## Commands

`init`, `write`, `sign`, `read`, `search`, `status`, `brief`, `sync`,
`reindex`, `import-space`, `owner-add`, `client-set`, `repo-add`, plus
`capture <event>` (the capture hook) and `mcp` (the local MCP server).
Here `sync` reconciles the page index with the markdown pages. It does
not move capture rows.

## Capture and retention

Each client has one capture sink. With `sink=local`, capture rows go to
the space `obs.db`, as with the stock hook. With `sink=commons`, they go
only to `capture/<client>/obs.db` under the Commons root, and the space
receives nothing. This version ships no command that copies capture rows
into a space, so a client on `sink=commons` is collecting capture that
only the capture database holds.

Capture is pruned on session start with the stock retention: rows older
than 30 days are dropped, and stored payload is capped at 3 GB, oldest
first. That pruning applies to `capture/<client>/obs.db` exactly as it
does to a local space, and it does not check whether a row was ever
copied anywhere. Plan disk for the capture database itself: it grows
between prunes, and rows past the retention window are gone. A failed
capture hook never blocks the agent: it writes the reason to stderr and
to `capture/hook-failures.log`, and the failed payload is not stored.

## Search performance

Search runs over the derived index. This version makes no latency
promise for search: the Commons search perf test is measured and
reported in its own non-blocking CI job, because shared runner speed
varies too much to gate a release on a latency number, and it is not
part of the blocking CI or release gates.

## Author

Neguiolidas.
