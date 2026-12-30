# Conscio Commons (local)

Conscio Commons is the local shared-memory package prepared for v4.13.0. It
stores pages as markdown with frontmatter, derives an FTS5/BM25 index that can
be rebuilt from those pages, and serializes writes through one writer with a
queue, lock, and idempotency checks.

## Surfaces

- `conscio-commons` — command-line interface for init, write, read, search,
  status, brief, sync, reindex, capture, and space import.
- `conscio-commons mcp` — local MCP server with four tools.
- `conscio_commons` — Python package used by both surfaces.

## Scope

This release is local-only. It makes no LLM call, opens no socket, and ships
no network transport, remote endpoint, pairing flow, or push command. The
threat model is accident, not adversary: a rule cannot be born by mistake,
and permanent rules require the owner signature.

## Author

Neguiolidas.
