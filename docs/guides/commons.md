# Conscio Commons (local)

Conscio Commons is the local shared-memory package prepared for v4.13.0. It
stores pages as markdown with frontmatter, derives an FTS5/BM25 index that can
be rebuilt from those pages, and serializes writes through one writer with a
queue, lock, and idempotency checks.

## Surfaces

- `conscio-commons` — command-line interface (commands below).
- `conscio-commons mcp` — local MCP server with four tools.
- `conscio_commons` — Python package used by both surfaces.

## Scope

This release is local-only and **Linux only**: the CLI refuses to run on
other platforms. It makes no LLM call and opens no socket in the tested
paths, and ships no network transport, remote endpoint, pairing flow, or
push command. The threat model is accident, not adversary: a rule cannot
be born by mistake, and permanent rules require the owner signature.

## Commands

`init`, `write`, `sign`, `read`, `search`, `status`, `brief`, `sync`,
`reindex`, `import-space`, `cache-sync`, `owner-add`, `client-set`,
`repo-add`, plus `capture <event>` (the capture hook) and `mcp` (the local
MCP server).

`cache-sync --client <name> --space <dir>` appends the rows of
`capture/<client>/obs.db` to `<space>/obs.db`. It only ever adds rows: it
never replaces or deletes the space database, capture ids are preserved,
and rows already synced stay in the space even after the capture prunes
them. The sync watermark lives inside the space database, written in the
same transaction as the rows it covers; the binding file next to the
database is a mirror of it. The command refuses, without touching the
destination, when the root is not a Commons root, the client is not
registered with `sink=commons`, the client has no capture, or the
destination has no binding mark, a divergent mark, or observations that
did not come from that capture. A binding mirror left behind the
in-database mark by a crash between the database commit and the mirror
write is accepted only when the space already holds the rows the mark
covers and coverage reaches the mark itself in the space or the
capture; an inflated mark without that proof refuses as divergent.
A failed capture hook leaves the payload
in `capture/failed/` for replay and never blocks the agent.

## Author

Neguiolidas.
