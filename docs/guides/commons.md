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

`cache-sync --client <name> --space <dir>` rebuilds `<space>/obs.db` from
`capture/<client>/obs.db`: the space database is a cache of that client's
capture, and the command replaces it wholesale. It refuses, without
touching the destination, when the client has no capture or when the
destination holds observations that did not come from that capture.

## Author

Neguiolidas.
