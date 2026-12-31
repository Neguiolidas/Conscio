# Changelog — Conscio

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Changed
- **CI `commons-perf` runs only on manual dispatch**, not on every push and pull request, and a failure there now shows red instead of being hidden by `continue-on-error`.

## [4.13.1] - 2026-12-31 — Blank Commons path arguments stay out of the current directory

### Fixed
- **Blank path arguments wrote into the current directory.** `Path("")` is `.`, so an
  empty or blank value for a path argument pointed at the cwd. Measured on 4.13.0:
  `sign --key-storage ""` and `owner-add --key-storage ""` wrote the private signing
  key `noosphere_ed25519.key` into the current directory (`sign` then failed with
  `unauthorized`, after the key was written); `--storage " "` created `" "/instance.json`
  there, and `mcp --storage " "` did so at startup; the capture hook with `--space " "`
  created `" "/obs.db`; `repo-add --path ""` registered the cwd as a verifiable repo;
  `import-space --space ""` read the cwd's `content_store.db`; `write --corpo-file ""`
  and `write --fields @` failed with `io_error`; `init` with an empty `--root` built a
  Commons in the cwd; the capture hook with `CONSCIO_COMMONS_ROOT` unset wrote
  `capture/hook-failures.log` there. Now every command except the capture hook refuses
  a blank `--root`, `--storage`, `--key-storage`, `--space`, `--path`, `--corpo-file`
  or `--fields @FILE` with a `bad_request` error that names the flag, and creates
  nothing. The capture hook treats a blank `--space` as missing and a blank root as
  unset: it still exits 0, prints the reason, and logs only when a root is set.
- **Explicit empty `--storage` is refused.** It used to mean "no identity" by accident
  of truthiness. Omit the flag for no identity.
- **A bad repo name poisoned `commons.yaml`.** `repo-add --name ""` (or a name outside
  letters, digits, `.`, `_`, `-`, or longer than 64 characters) saved the key before any
  check. The next load refused the file with `config_insecure`, so every later command
  failed, `owner-add` and `search` included. Now `load()` and `save()` share one
  validation, and a bad name is refused before the file is touched, with a
  `bad_request` error (field `name`). A 4.13.0 user already in this state can recover by
  deleting the invalid entry under `repos:` in `commons.yaml` by hand; the file stays at
  mode 0600, and the next command works.
- An explicit `.` and every omitted optional argument behave as before.

## [4.13.0] - 2026-12-31 — Commons: shared memory between agents (local)

### Added
- **Conscio Commons (`conscio_commons`, `conscio-commons` CLI).** Local-only
  shared memory between agents: markdown pages with frontmatter, a derived
  FTS5/BM25 index rebuildable from scratch, a single writer with queue, lock
  and idempotency, a capture hook, space import, and a local MCP server
  with four tools. Linux only. It makes no LLM call and opens no socket in the
  tested paths. Threat model is accident, not adversary: a rule cannot be born by mistake, and permanent rules require
  the owner signature. This version is local-only and ships no network transport,
  remote endpoint, pairing flow, or push command.
- **Capture hook.** `conscio-commons capture <event>` records tool calls and
  compaction events into the space's `obs.db`, in the same store and record
  shape as the stock hook. A failed capture never blocks the agent: it writes
  the reason to stderr and to `capture/hook-failures.log`, and the failed
  payload is not stored. No search latency is promised.

### Fixed
- **Wake hook on Windows.** `conscio_wake.py` imported `fcntl` at module top,
  so every run died with `ModuleNotFoundError` on Windows. It now imports
  tolerantly and locks through `msvcrt.locking` on Windows, `flock` elsewhere.

- **MCP Skills `--skills-root` (SEP-2640 follow-up).** An unreadable user
  root no longer poisons the catalog: it is skipped at load with a log
  line and the bundled skills still load. Empty `--skills-root` is
  refused; nonexistent vs. existing-non-directory roots fail with
  distinct messages (`does not exist` / `is not a directory`). The
  fail-fast now runs before any capability is persisted, so a refused
  boot leaves no `skills` capability behind. A directory without
  `SKILL.md` is skipped with a log line, skip logs now carry the skill
  directory path, and the within-one-root collision claim is corrected
  (no collision is possible within a root). `--skills-root` survives
  `conscio init --repair` (recovered from the old entry like `--model`);
  a plugin update still drops a hand-added flag from the recreated
  `.mcp.json` — see the Skills guide.

## [4.12.0] - 2026-11-07 — MCP Skills serve user skills

### Added
- **MCP Skills extension (SEP-2640): serve the plugin's skills over MCP.**
  With `--enable-skills` (persisted per space like `--enable-relay`, via the
  `skills` capability), the server declares
  `capabilities.extensions["io.modelcontextprotocol/skills"]` with
  `{"directoryRead": true}` in `initialize` and implements `skills/list`,
  `skills/get` and `resources/directory/read` as protocol-level methods —
  not tools, so nothing new appears in `tools/list`. The two canonical
  plugin skills (`conscio`, `conscio-relay`) are served as `skill://`
  resources readable via `resources/read`; each entry carries its YAML
  frontmatter verbatim (as parsed JSON) and a complete `{uri, digest, size}`
  manifest with `sha256:` digests. Gate off (the default): the three methods
  answer `MethodNotFound`, `initialize` declares no extension, and
  `resources/read` of a `skill://` URI is `-32602`, as before.
- **MCP Skills extension (SEP-2640): `--skills-root <dir>` unions user skills
  with the bundled ones.** Each subdirectory of the given directory is one
  skill (`SKILL.md` with YAML frontmatter, `name` equal to the directory
  name); bundled skills load first, user skills second, and a user skill with
  the same `name` wins the collision, logged on stderr with both paths
  (`[conscio-mcp] skills: overriding skill 'X' from <bundled dir> with <user
  dir> (user root wins)`). Within one root no collision is possible (a
  skill's `name` must equal its directory name, and directory names are
  unique within a root); only collisions between the two roots exist. A
  user root equal to the bundled root loads once, with no override log.
  Every per-skill validation is reused
  unchanged for user skills, so a bad user skill is excluded at load with a
  log line and the server still starts (content failures; an inaccessible
  skill directory is quarantined instead — see the quarantine bullet
  below). Fail-fast, gate-gated: with the
  skills gate on (`--enable-skills` or the persisted `skills` capability), a
  `--skills-root` that is not an existing directory refuses to start (exit
  2, `conscio-mcp: --skills-root '...' does not exist;
  refusing to start`); with the gate off the flag is inert — the lazy
  catalog is never loaded, so a bad path changes nothing. `--skills-root`
  never implies `--enable-skills`. Tests: 11 new in
  `tests/test_mcp_skills.py` (60 total); MCP battery green (235 passed).
  (Follow-up, still unreleased: 5 more tests in `tests/test_mcp_skills.py`
  — unreadable root/subdirectory, missing `SKILL.md`, and the fail-fast
  through real `main()` — 70 total (1 for the B1 fix + 4 for the quarantine,
  see below); MCP battery 240 passed.)
- **MCP Skills: inaccessible skill directories are quarantined, not
  skipped.** An unreadable skill directory (chmod 000 on the directory,
  its `SKILL.md`, a manifest file, or a subdirectory) is moved at load to
  `<root>/.quarantine/<name>-<timestamp>/` (nothing is deleted), the rest
  of the catalog loads normally, and the next invocation of that skill
  (`skills/get`, `resources/directory/read`, `resources/read`) attempts a
  lazy repair: restore 0o700 on directories and 0o644 on files, then move
  it back. A repair that fails (e.g. the root is read-only, or the skill
  is now invalid) keeps the skill quarantined and answers with a clear
  error; a name collision on the way back loads the existing skill into
  the snapshot instead (when valid), so the call proceeds with the
  current skill — an invalid or inaccessible collision keeps it
  quarantined. Directories are restored to 0o700 (least privilege: only
  the owner needs to read/traverse), which keeps the repair bandit-clean
  (no B103). Content failures (invalid frontmatter, limits, bad name)
  are still excluded at load with a log line. Renaming a directory to a
  different parent updates its `..` entry, so the quarantine move chmods
  the directory to 0o700 first (a symlink needs no chmod). A skill
  directory that is a symlink escaping the root is never served, on
  any load path: the escape check lives in `_load_skill` (root as a
  parameter), so the collision load and the repair path go through the
  same gate as the initial load. Tests: 5 new in
  `tests/test_mcp_skills.py` (71 total, including a pinning test that
  an escaping symlink is not served via `skills/get`, `resources/read`
  or `resources/directory/read` when a skill of the same name is
  quarantined); 5-file MCP battery 118 passed; full suite 5,298 passed,
  22 skipped, 7 xfailed, 0 failures, 0 warnings.
  (Review v5 follow-up: the pytest cleanup warnings are gone — the
  test helper now restores permissions recursively, including chmod-000
  subdirectories.)
- Decisions (explicit, not omissions): a single gate — `directoryRead` is
  always `true` when the extension is declared, there is no state with
  skills on and directory read off; splitting them needs a second flag.
  `resources/list` is unchanged: discovery is via `skills/list` and files
  are addressable via `resources/read` (SEP-2640 §3, §6). No `ttlMs` or
  `cacheScope`: the declared protocol is at most `2025-06-18` (those arrive
  with `2026-07-28`, SEP-2549).
  `initialize` keeps its pre-existing leniency (non-dict params are treated
  as `{}`); only the three skills methods reject non-dict params with
  `-32602`. Frontmatter: a BOM is stripped and CRLF is accepted (explicit
  `\r\n` -> `\n` normalization, not `splitlines()`), the skill stays
  valid. Binary skill files ride in `ReadResourceResult` as
  `BlobResourceContents` (`{"uri", "mimeType", "blob"}` with base64);
  bytes that decode as UTF-8 ride in `"text"`.
- Known debts: `skills/list` is single-page (no `nextCursor`; an unknown
  cursor is `-32602`) — paginate by offset when a third skill arrives or
  the catalog passes 10. No file watching: editing a `SKILL.md` needs a
  server restart. Per-skill limits are the SEP's: 512 files and 16 MiB
  total; a skill breaking either, or with invalid frontmatter, is excluded
  at load (logged to stderr) and the server still starts.
  No output frame cap: input frames are capped, output frames are not
  (known asymmetry — a huge skill entry serializes whole).
  Known limitations: anchor expansion ("billion laughs") is NOT bounded
  by a node count — in PyYAML 6.0.3 aliases resolve to shared references,
  so a loader-side construct count sees ~100 nodes for a document whose
  traversal expands to hundreds of millions (measured: `_is_json_value`
  takes ~9x longer per added level, 0.016 s at 5 levels to 1.31 s at 7);
  the count was not shipped as a false guard. The 64 KiB frontmatter cap
  above still bounds the raw input. A hardlink to a file outside the
  skill directory is served as if it were inside: skill directories are
  trusted local package assets, so only symlinks are escape-checked. The
  gate-persistence test covers `resolve_capability` + `Bindings` wiring,
  not the real boot path in `main()` (verified by reading `server.py`).

### Fixed
- **MCP Skills extension (SEP-2640): hostile-review fixes.** Frontmatter
  outside the JSON subset (YAML date, bytes, ...) no longer kills the
  process in response serialization: the skill is excluded at load with
  a log line. A frontmatter parse raising outside `yaml.YAMLError`
  (e.g. `RecursionError` on 2000 nested levels) now poisons only that
  skill. `resources/read` of a NUL (`%00` / literal) or non-string URI
  answers `-32602`, not `-32603`. `skills/list`, `skills/get` and
  `resources/directory/read` reject non-dict params with `-32602`.
  Symlinks escaping the skill directory no longer enter the manifest
  (the file is dropped with a log; `SKILL.md` escaping excludes the
  skill), and a skill directory symlink escaping the skills root is
  excluded; `directory_read` is served from the snapshot, never the
  disk, and `read_file` resolves URIs against the snapshot too. The
  512-file / 16 MiB limits are pre-checked with `stat()` before any
  content is read. An unreadable manifest file quarantines the whole skill
  (see the quarantine bullet above) instead of vanishing silently. MIME
  types come from the
  original 5-suffix map first (`.md`, `.json`, `.txt`, `.yaml`, `.yml`),
  with the stdlib `mimetypes` module as fallback for other suffixes.
  `skills/get` docstring corrected: the lookup is by URI in the
  single-page catalog, not "even if it never appeared in a listing".
- **MCP Skills extension (SEP-2640): hostile-review fixes, cycle 2.**
  Non-finite frontmatter floats (`.nan`, `.inf`, `1.0e+999`) exclude the
  skill instead of reaching the wire as invalid JSON (`NaN`/`Infinity`).
  A malformed URI (`skill://[::1/x`) answers `-32602` from both
  `resources/read` and `resources/directory/read` instead of leaking a
  `urlparse` `ValueError` as `-32603`. Falsy non-dict params (`[]`, `""`,
  `0`) are rejected with `-32602` by the skills methods; params-absent
  requests (`ping`, `initialize`, `skills/list`) still work. A `SKILL.md`
  that alone exceeds the 16 MiB cap is excluded by `stat()` without being
  read. The limits pre-check no longer counts symlinks escaping the skill
  directory. Empty directories are recorded in the snapshot and listed by
  `resources/directory/read` (`inode/directory`); reading one answers an
  empty list. The frontmatter block is capped at 64 KiB before parsing.
  Line endings: only CRLF and LF split frontmatter lines — a lone CR is
  not a line break, so a CR-only `SKILL.md` fails frontmatter parsing and
  the skill is excluded (documented behaviour, not a regression). Tests:
  the chmod-000 test skips under root; the MIME test pins only the
  5-suffix map; the digest-test comment is corrected.
- **CI (SEP-2640): ruff + pyright clean (`f2900d4`).** Ruff: BOM strip via
  `removeprefix`, import order in `tests/test_mcp_skills.py`
  (`test_mcp_protocol` import moved up), unused `sys` import removed,
  `re.DOTALL` for `re.S`. Pyright: `frontmatter is None` guard alongside
  `not ok` in `SkillsCatalog._load_skill`.

## [4.11.0] - 2026-10-24 — The Council stops rubber-stamping

### Fixed
- **The deterministic Council no longer approves everything.** In a live
  audit of another project every finding sent through
  `engine.council()` came back `proceed` with four clean voices, including
  questions whose own text carried the evidence against
  ("adopt host hugepages given no measured gain and one SIGBUS crash").
  Three defects together: (1) with no judge configured the Council runs
  deterministic — expected behavior, but nothing flagged that "proceed"
  had read no content; (2) the deterministic trait table had no trigger
  for **failure evidence** (crash, SIGBUS, regression, no measured gain)
  nor for a **check declared missing** (never run, not reviewed, nobody
  has looked), so the negation rule only switched the `verified`
  mitigator off and never turned the absence into risk; (3) one voice
  alone in hold could not hold the Council (2-hold rule).
- Two new risk traits: `failure_evidence` and `missing_check`, with
  atomic patterns that start with their own negation word. Round 2 adds
  `security_exposure`, `procedure_violation`, `data_loss_risk`,
  `remediation` (the action IS the fix — cancels failure evidence),
  `premature_closure`, `pending_step`, and `mitigator_denied`, plus a
  PT-BR lexicon and a Unicode tokenizer (nao/ninguem are one word).
- Aggregation by summed score: each voice scores its own traits (risk
  adds, mitigators subtract), the Council decides on the SUM of the
  four voices (hold from 2, veto from 5); the engine state votes keep
  the old rule and the stricter part wins. Additive `trait_score`
  fields and the pure `council_trait_scores()`.
- Honest boundary: heldout kappa 0.105 -> 0.352 (dev 0.135 -> 0.706,
  target 0.45 not reached); 14 of 53 heldout cases light no trait. The
  judged mode is unchanged — with the judge loaded, calibration comes
  from the judge.
- Known severity skew: an OPEN finding that already shows a failure
  (black screen on cold boot, respawn loop) comes back `veto` instead
  of `hold` — failure evidence weighs 5 even when the fix is planned.
  A "pending + failure = hold" rule is the next candidate, but needs
  fresh labeled data to be tuned without poisoning the heldout.
- Known trigger that misleads: `verified` discounts 1 even when the
  verification was PARTIAL (the api_no_guard audit case lights
  "guard ... verified" and exits at hold instead of veto).


## [4.10.0] - 2026-10-22 — The Codex wakes itself, and the wheel ships its lock

### Added
- **The Codex reactor wakes an idle Codex session on relay traffic.**
  The Codex CLI has only a Stop hook for the relay, and a Stop hook cannot
  wake an idle session: an idle Codex noticed nothing until a human typed.
  The new `react` subcommand of the plugin hook (`conscio_wake.py react`) is a
  long-lived, read-only process that queues **one notice** per outstanding
  batch of unread messages into the Codex session with
  `codex queue --thread <session uuid> --message "relay: <Name> replied"`.
  The notice is a label, never content: sender names only, no message text and
  no message ids (`relay: Claude replied`, `relay: Claude, Gemini replied`,
  and `relay: new message` while a message is still only a spool file). One
  latch holds the notice until everything is read — spool empty *and* no
  unread row — so a burst is one notice, not one per message; an outstanding
  notice still unread after 30 min queues one more, a failed queue retries
  the same batch on a backoff (60 s, doubling, capped at 15 min) with the
  error kept in the state file, and the reactor exits 0 when the Codex process
  dies (`--owner-pid`). The Codex core idle-gates the durable queue, so the
  reactor does not detect idle itself and does not re-queue an outstanding
  batch. The reactor reads `CONSCIO_CODEX_BIN`, `CONSCIO_REACT_DEBOUNCE_S`
  (3 s), `CONSCIO_REACT_RENOTIFY_S` (1800 s), `CONSCIO_REACT_RETRY_BASE_S`
  (60 s), `CONSCIO_REACT_RETRY_CAP_S` (900 s), `CONSCIO_RELAY_ROOT` and
  `CONSCIO_SELF_ID`; its lock and state live in `<space>/reactors/`.
  The Codex `SessionStart` hook only spawns the reactor: it never runs the MCP
  server's interpreter and never blocks the session open. When it cannot
  resolve the space cheaply, it hands the reactor the plugin's `.mcp.json`
  path (`--mcp-config`) and the reactor resolves the space on its first
  iteration, under the server's own interpreter, with a 60 s timeout. An
  unusable `.mcp.json` — absent, invalid JSON, or without `mcpServers.conscio`
  — is refused, not guessed: the cause is printed on stderr (`invalid
  .mcp.json at <path> (no mcpServers.conscio)`, and the two sibling causes
  for a missing `--storage` and a missing interpreter) and the reactor exits
  3. While the space is unknown, the reactor's output goes to
  `~/.conscio/reactor-logs/<session>.log`.
- **The shipped plugin arms the Codex reactor; no hand edit is needed.**
  Claude Code and the Codex share one `hooks.json`, and the shipped one never
  called the reactor: the `SessionStart` had no `codex_session_start` and the
  `Stop` called the Claude guard, which asks Claude for a waiter and exits 2.
  The `SessionStart` gains one entry (`codex_session_start`, with the
  plugin's own `--storage`; on Claude it is a no-op — an unknown host means
  Claude behaviour), and the `Stop` keeps calling `stop`: the hook now reads
  its payload once, before anything else, and a Codex host — its transcript
  under the Codex sessions root — is handed to the reactor path, which never
  returns 2. A Claude payload keeps the previous behaviour exactly: exit 2
  with the arming command on stderr. The plugin cache no longer has to be
  edited by hand.
- **The phantom-tool guard scans the whole hooks package.** A
  `conscio.<x>` citation in an asset is read by file type: in Markdown it
  names a tool and stays strict (the known-tools list plus a hand-kept
  module list — a real module cited as a tool is still a phantom there);
  in a hook's `.py` it names an import, and the module must exist
  (probed with `find_spec`, never imported). The seven files under
  `conscio_honesty_pkg/` — previously never scanned — are covered, and a
  test pins that every `.py` on disk under `hooks/` is in the scan
  (`e311190`, `df6bc2f`, `8a231a4`).

### Fixed
- **The MCP server answers `resources/templates/list` instead of refusing it.**
  The server advertises the `resources` capability but routed only
  `resources/list` and `resources/read`; `resources/templates/list` fell
  through to `MethodNotFound` on every client connect (measured: the OpenCode
  client logs `failed to list MCP resource templates:
  unknown method 'resources/templates/list'` at every session start, for
  every session). The route now returns `{"resourceTemplates": []}` — the
  resources this server offers are static and live in `RESOURCE_DEFS`, so the
  honest answer is an empty template list, not an error.
- **A broken `initialize` hook costs the request, not the server.**
  `Dispatcher.handle` ran the `initialize` hook (`on_initialize` →
  `engine.enable_host_act`, the `--enable-act` host-manifest wiring) outside
  its per-message `try` block, unlike every other route: an exception there
  escaped `handle`, escaped the `serve()` loop and killed the process with no
  response at all — the failure the client reports as
  `MCP server process exited` mid-session. The hook is now guarded and
  answers `INTERNAL_ERROR`; the server keeps serving the next request.
- **A client that vanishes no longer takes the server down with a traceback.**
  `_write` raised (EPIPE / closed file) straight into the `serve()` loop when
  the reader disappeared between requests. `_write` now reports the failure
  and `serve()` returns: teardown reads as a clean exit (verified with the
  real binary: exit 0, stderr carrying only the startup banner), not as a
  crash.
- **The lock carries the runtime dependency the wheel needs.**
  `pyproject.toml` has required `cryptography>=42` at runtime since
  `26db5c6`, but `uv.lock` was never relocked, so an install from the lock
  left it out. The lock now carries `cryptography`, `cffi` and `pycparser`.

---

## [4.9.3] - 2026-10-14 — The wheel ships its data, and the silence warns

### Fixed
- **The package now ships the data files it reads at runtime.**
  `model-providers.json`, `presets/axes/*` and `presets/voice/*` were absent
  from the published 4.9.2 wheel *and* sdist (measured: 32 of the 35 tracked
  non-`.py` files under `conscio/` shipped, three did not), so every installed
  copy ran with no provider table, no voice preset and no axis pack. Nothing
  failed anywhere: `provider_specs.load_provider_specs()` is only reached
  through the hub, which catches it, `resolve_voice_preset` returns `''` and
  `axis_pack._read_pack` returns `[]` — advisory by design, invisible in
  practice. The three paths are now listed in `[tool.setuptools.package-data]`,
  which feeds both the wheel and the sdist (re-measured: 35 of 35).
- **A release gate that judges the artifact, not the source tree.**
  `tests/test_wheel_contents_guard.py` stages the tracked tree with `git ls-files`
  and builds a wheel from that staging area, then asserts every non-`.py` file
  tracked under `conscio/` is in the wheel's namelist; exceptions live only in
  a documented `EXCLUDED` dict, and the three families above may never be one.
  `.github/workflows/release.yml` runs the same check against the exact wheel
  it is about to publish, before the upload. Building in place was the second
  half of the bug: a stale `build/` and `conscio.egg-info/` re-inject files the
  configuration no longer lists, which kept the check green after the fix was
  reverted (observed twice before the guard was made to stage its own copy).

### Removed
- **`provider_specs.provider_types()` and `provider_specs.default_base_url()`**
  (and their whitelist entries in `vulture_whitelist.py`). Dead code: zero
  callers in `conscio/`, and the only callers anywhere were three assertions in
  `tests/test_provider_specs.py`, which now read `load_provider_specs()`
  directly. Whitelisting dead code is how it survives; it gets deleted instead.
  The claims those tests carried survive where they belong: "every provider has
  a non-empty base_url" already lives in `test_spec_table_loads_and_validates`,
  and mirror-vs-JSON drift is now measured against the hub's fallback mirror
  (`conscio/hub/providers.py::_MIRROR_BASE_URL`, extracted from the `except`
  branch so it can be measured at all).
### Changed
- **A missing or unreadable data file warns once instead of vanishing.**
  `resolve_voice_preset`, `axis_pack._read_pack` and the hub's
  provider-spec fallback each emit one warning per process, naming the exact
  path involved. The two failures are told apart, by text and by test: a file
  that is NOT THERE is the 4.9.2 packaging bug, and a file that IS there but
  will not load (an unparseable or non-UTF-8 axis pack; a preset path that is
  not a file) is a different case. Both warn, and neither is ever confused
  with the other. The deliberate off switches stay silent and are pinned
  by tests: `voice_preset=""` or `"none"` (constructor argument, or
  `CONSCIO_VOICE_PRESET` including set-but-empty) and `axis_packs=[]`. The hub
  mirror now logs the `ValueError` it falls back on — its own comment already
  promised the spec loader would be loud, and the loader only raises.

## [4.9.2] - 2026-10-12 — One install path, and a waiter that wakes

### Added
- **Upgrade path from a materialized install (v2.11 through v4.9.1)**: the
  old `conscio init --host claude-code` copied hooks, commands and skills
  into `~/.claude`, registered hook groups in `settings.json` and wrote an
  MCP entry into `~/.claude.json` (its `--storage` pointed at the legacy
  space). This release makes the plugin the only install path (see
  Removed) and resolves what the old install left behind:
  - **B7 resolver state**: when a Claude Code plugin boots with neither a
    plugin space nor a durable space, the resolver reads the old
    `mcpServers.conscio` entry's `--storage` argument (from `~/.claude.json`,
    or `$CLAUDE_JSON`). If that path is a live space (`instance.json`) and is
    not the default-label slot, it is adopted instead of minting a fresh
    identity — a custom-label legacy space (e.g. `instances/my-laptop`) is no
    longer silently orphaned. Any missing entry or wrong-shape file is no
    evidence and the resolver never raises (top-level null/list/string,
    `mcpServers` that is not a dict, `args` that is not a list of strings, or
    `--storage` without a value all fall through to B4/B6); a path without
    `instance.json` is no evidence too. The pointer the MCP server writes on
    the adoption makes the result survive the evidence being cleaned up
    (B1 on the next boot).
  - **`conscio space migrate --keep plugin|durable`** resolves a B3 conflict
    (two live copies of a space): after the liveness gates a plain migrate
    applies to the copy being archived (with `--keep plugin` the durable copy
    too — an active process or a recent write on that path defers the rename,
    exit 2), the copy not kept is **renamed** (never deleted) to a
    `.superseded-<UTC>` sibling, with the undo printed. `--keep durable`
    archives the plugin copy (the plugin then adopts the durable space, B2);
    `--keep plugin` archives the durable copy and the normal flow moves the
    plugin copy into the durable slot. Without `--keep` a B3 still refuses
    (exit 2), and its reason now names this command; `--keep` on a non-B3
    state exits 2 and touches nothing.
  - **`conscio init --host claude-code --remove-legacy`** (new flag, valid
    only with `--host claude-code`) moves every leftover into
    `~/.conscio/legacy-backup/<UTC>/` keeping the relative layout, prunes
    only the Conscio hook entries in `settings.json` (user entries in the
    same group survive; a group or event is dropped only when it ends
    empty) and the `mcpServers.conscio` entry — `~/.claude.json` is rewritten
    only when it actually has that entry (each rewrite through the
    backup+verify path) — and never deletes. It parses both JSON files before
    moving anything: an unparseable one is exit 2, naming the file, touching
    nothing. It is
    identity-guarded: the "stranded space" it protects is only the one the
    legacy Claude install was bound to (the MCP entry's `--storage`, else the
    Stop hook's `--storage` that v4.5.4+ wrote, else the default claude-code
    slot) — other runtimes' live spaces are never blocked; if that space is
    live and the plugin resolves elsewhere it refuses (exit 2) and says to
    start Claude Code once, and `--retire-previous-space` proceeds instead,
    leaving the space on disk, untouched, no longer run. A second run prints
    "nothing to remove".
  - **SessionStart legacy notice**: the awareness hook prints one line (stat
    only, OSError-safe: an unreadable dir is skipped, never raised — total
    on Python 3.10-3.13) when legacy hook files are still under the claude
    dir's `hooks/`, naming the `--remove-legacy` command; no hooks dir means
    no line, and the hook keeps its always-exits-0 contract. The wizard lists
    the same leftovers after the two `/plugin` lines.

### Changed
- **wake**: the Stop hook no longer announces relay messages at turn end. It
  asks once for the agent to arm a **waiter** — a wait-and-exit process
  started with the agent's background tool — and the waiter polls the agent's
  mailbox and spool, waking the idle session when it exits (Claude Code and
  zcode). Agents that never received a relay message are never asked: the
  guard checks the agent's spool directory before asking anything, and at
  most one turn end in a row is forced (`arm_blocked` alternation).

### Removed
- **`wake-off`** and **`wake-cursor.json`**: the guard keeps no cursor and
  honours no opt-out file; a live waiter stands down on its own.
- **`conscio.robustez`** (shipped in 4.9.0 and 4.9.1) is removed with no
  deprecation shim; importing it raises `ModuleNotFoundError`. Each kept
  guarantee now lives in the product: redirect refusal and the
  response-size cap in `agency/adapters.py`; credential redaction in
  `agency/fallback_multi.py`; failure classes in `failure.py`; the
  untrusted-data envelope in `conscio/untrusted.py`; verifier-unavailable
  reporting in `pipelines.verify`. The other modules had no consumer in
  the product or duplicated a rule it already had. For code still pinned
  to 4.9.x: `robustez.ingest` checked only the first URL of a redirect
  chain against its SSRF blocklist, and `robustez.ssrf` let a hostname
  with a root dot through.
- **`conscio.integrations.claude_code.materialize`** (shipped in 4.9.0 and
  4.9.1) is removed with no deprecation shim; importing it raises
  `ModuleNotFoundError`. The Claude Code plugin is the only install path:
  `conscio init --host claude-code` (with or without `--repair`) writes
  nothing — no space, no `~/.claude` file, no `settings.json`, no
  `~/.claude.json` — prints the two `/plugin` commands and exits 0; Claude
  Code assets (commands, skill, hooks) are distributed and updated
  exclusively via the plugin. Each kept guarantee now lives in the product:
  `govern status` finds the capture space through
  `installer.durable.known_plugin_data_dirs`, and the honesty hooks are
  vendored in the plugin assets tree, which the marketplace copies verbatim.

### Fixed

- **noosphere signing**: `cryptography` is now a core runtime dependency.
  4.9.0 added Ed25519 signing to the noosphere but declared `cryptography`
  only in the `dev` extra, so on a plain `pip install conscio`
  `conscio noosphere publish` failed with `ModuleNotFoundError` and import
  rejected every signed artifact as `signature_invalid`. A missing
  `cryptography` now raises `ImportError` from `verify_signature` instead
  of being reported as a forged signature.

- **liaison (watcher)**: Drain recipient's own spool (`spool.ingest`) on every
  tick before polling, leaving message read status untouched (`read_ts =
  NULL`). Since v4.5.4 (`47fd1f8`), an agent running a supervised watcher
  without a separate reactor or active MCP session could have incoming messages
  sit uningested in its spool directory; `tick_once` now drains its own spool
  whenever `liaison.db` exists, with failures logged non-fatally to stderr.

- **agency failure classes**: two new `FailureClass` values stop the provider
  retry loop from repeating a request that cannot succeed. `400`, `404` and
  `422` classify as `INVALID_REQUEST`; `402`, and a `429` whose JSON error code
  is `insufficient_quota` or starts with `billing`, classify as `QUOTA`. A
  plain `429` stays `RATE_LIMIT`. The error code is `error.code` when that is a
  string, otherwise `error.type` when that is a string, otherwise none. Only a
  `429` body is read: at most its first 4 KiB, and the read ends at a 2-second
  deadline (`ERROR_BODY_DEADLINE_S`). Before each read the response socket's
  timeout is set to the time left, so a silent body or a slow drip ends at the
  deadline: measured at 2.00 s both for a body that never arrives and for one
  byte every 0.9 s, where it previously returned at the headers (0.00 s). That
  is a cost: each `429` attempt now waits up to 2 s for a body that never
  comes. If the response socket cannot be reached, the deadline is checked only
  between reads, and a read already in flight may still wait one request
  timeout. A body that is not complete JSON within those limits yields no code.
  The fallback adapter does not retry either class on the same provider:
  `MultiProviderFallbackAdapter` moves to the next provider at once. The
  gateway still sends one request at T3 after a `400`, as before, because an
  unsupported `response_format` is what T3 fixes. The HTTP adapter
  (`adapters.py`) parses `Retry-After` (seconds or HTTP-date) onto the error
  and nothing more. `MultiProviderFallbackAdapter` acts on it, and only for
  `RATE_LIMIT`: a value above `backoff_max` advances to the next provider at
  once, and a value within the cap is the minimum wait before the next attempt
  on the same provider. That wait is slept only between attempts, so it has no
  effect when `retry_per_provider` is 1. The gateway does not read
  `Retry-After`. A body read that fails, with any exception, still surfaces as
  `AdapterHTTPError` carrying the status and `Retry-After`.
  **Behaviour change:** an exhausted fallback chain now raises
  `ProvidersExhausted` (an `AdapterError`, same message) and is classified by
  its last provider's error instead of as `PERMANENT`. Through a multi-provider
  chain, a schema `400` and a timeout now reach T3 in `OutputGateway`; both
  stopped at T2 before. A single adapter already reached T3 for both. A single
  adapter's `402` also changes: it stops at T2 after one request (`QUOTA`),
  where previously it sent a second request and reached T3. `QUOTA`,
  `RATE_LIMIT` and outages (`5xx`, connection refused) stop at T2 through a
  chain, as they did before. `QUOTA` stops the lower tiers at once, because
  every tier calls the same provider. A `GatewayError` now names the class it
  stopped on for a permanent, quota or invalid-request stop: `permanent
  failure:`, `quota failure:` or `invalid request failure:`. A chain that ends
  on an outage or timeout reads `adapter call failed (provider_outage)` or
  `(timeout)`, where previously it said `permanent failure:`. `FailureGovernor`
  is instantiated nowhere in `conscio/`, and nothing there calls `record()` or
  `is_open()`, so no runtime circuit breaker changes.
  `FailureGovernor.record()` now counts a `QUOTA` or outage failure as
  retryable; an exhausted chain's such failure used to arrive as `PERMANENT`
  and was marked permanent.

- **verifier unavailable**: when the observation store cannot be opened or a
  pointer lookup raises `sqlite3.Error`, `pipelines.verify` reports those
  criteria in a new `unverified` list with `verifier_unavailable: True`
  (fail-closed, `pass: False`) and records the error class in a top-level
  `reason` string. Only pointer-shaped evidence (`obs:<digits>` or a 64-hex
  blob hash) can be `unverified`; prose evidence fails with "evidence is not a
  resolvable pointer" whether the store is up or down. The `obs:` digits are
  ASCII, at most 19 significant (leading zeros stay valid) and at most
  2^63−1 (SQLite's INTEGER maximum): evidence `obs:` followed by non-ASCII
  digits or a number SQLite cannot store used to make `verify` raise or, for
  other-script digits, resolve as the ASCII number, and it now fails as not
  a resolvable pointer. A suffix with more than 19 significant digits used
  to crash `verify` with a ValueError (CPython caps int() conversion at 4300
  digits, leading zeros counted) and now fails as not a resolvable pointer;
  a zero-padded well-formed id resolves through `engine.verify` exactly like
  its ASCII spelling (it used to crash at the lookup).
  Pre-existing since v4.6.0. Lookup queries and store
  opening run under `engine._obs_lock`. A failure midway through verification
  preserves any criteria that already verified. `gate:vetoed` payloads now
  carry `unverified_criteria` and `verifier_unavailable`.
  **Behaviour change:** `verify` results now include `"unverified"` and
  `"verifier_unavailable"` keys on all paths; an unavailable or locked
  observation database is no longer reported as a forged pointer, prose
  evidence keeps failing as a non-pointer, and cached connection or database
  lookup errors no longer escape unhandled.

### Security

- **agency adapters**: model calls no longer follow redirects. `urllib`
  re-sent `Authorization`, `x-api-key` and `x-goog-api-key` to the redirect
  target, including a different host. A 3xx now fails as a permanent error
  (not retried) whose message names only the target's origin
  (`scheme://host:port`), never its path, query, fragment or credentials.
  **Behaviour change:** a provider configured at `http://` that redirects to
  `https://` used to work and now fails; point `base_url` at the final address.
- **agency adapters**: a response body larger than 32 MiB is refused instead
  of being read into memory whole.
- **agency adapters**: error messages name the endpoint without userinfo,
  query string or fragment; any of them can carry a key or token, and these
  messages reach the ledger and the event bus.
- **fallback adapter**: provider errors are redacted with the product's
  `SecretMask` plus the exception-only patterns, before they are logged. The
  old redactor stopped at the first match of each prefix, so a second key got
  through. It also missed `ghp_`, `AKIA` and `xox` tokens, and a value after
  `Authorization:` or `api-key:` (it cut at the space right after the colon,
  so nothing was redacted). Exception messages are redacted more aggressively
  than tool output: `bearer <word>` (any case) and `api_key = <value>` are
  hidden even when they are prose. The shared `SecretMask` used on tool
  output is unchanged.
- **credentialed sites**: the other four modules that send a credential
  (`hub/providers`, `decision_adapter`, `liaison/relay_net`, `session_rag`)
  no longer follow redirects either, so `Authorization: Bearer` and API keys
  are never forwarded to a redirect target. A test now fails the build if any
  module that names a credential header reaches a redirect-following urllib
  opener or imports `requests`, `httpx`, `aiohttp` or `urllib3`.
  **Behaviour change:** a provider whose model listing redirects now gets the
  static fallback list (`probe_models` returns `source="fallback"`); point
  `base_url` at the final address.
- **untrusted-data envelope**: one envelope (`conscio/untrusted.py`) now wraps
  the peer text on these paths: the Noosphere trial (goal and step rationales
  reach the Skeptic enveloped, source `noosphere-trial`), the peer lines of the
  relay transcripts (`auto_respond`, `cognize_respond`, `initiate`), and stored
  relay exchanges. Two paths are not wrapped, a known limitation pinned by
  strict xfail tests: the Skeptic prompt JSON-dumps a proposal's args unwrapped,
  and recall cuts stored exchanges at 300 characters in the cognize prompt,
  which can lose a stored envelope's close marker and guidance. Any case, and
  any Unicode whitespace between the letters, of the words `UNTRUSTED FOREIGN
  DATA` is rewritten to `UNTRUSTED_FOREIGN_DATA` in one linear pass, in the
  body and in the source line. Brackets are left as they are in the body; the
  source line loses its brackets. Unicode "format" controls (category Cf:
  zero-width space, soft hyphen, BOM, bidi overrides) and lone surrogates
  (category Cs) are dropped first, so the id hash and the enveloped peer text
  are always UTF-8 encodable. Our own `me:` rows are not filtered, so a lone
  surrogate in one reaches the prompt as it is. Every HTTP request in
  `adapters.py` goes through `_post_json`, which calls `json.dumps` and so
  escapes the surrogate; this does not crash today. A forged `me:` line inside
  peer text stays between the id-bearing markers, so it is still data. The open and close markers carry a
  16-hex content-derived id (sha256 of the final body, truncated; the output
  stays deterministic): a close marker without this envelope's id does not end
  the data. Documented limitation: look-alikes built from homoglyphs (e.g. a
  Cyrillic Е), combining marks (e.g. U+0301), invisible Default_Ignorable
  characters that are not Cf (variation selectors U+FE00-FE0F, U+034F, Hangul
  fillers U+115F, U+1160, U+3164, U+FFA0) or the braille blank U+2800 survive the
  rewrite and can read as a marker; the id still keeps them from closing the
  envelope. Relay transcripts state the rule once, in `TRANSCRIPT_GUIDANCE`,
  which names no id, and every peer line keeps its id-bearing open and close
  markers. Stored exchanges and the Noosphere trial keep the per-envelope
  guidance line, which names that envelope's id.
  **Behaviour change:** relay prompts now carry envelopes, so they get longer.
  Which rows reach the prompt does not change: `max_prompt_chars` bounds the
  conversation text, measured before wrapping, and the envelope adds on top of
  it 118 characters per surviving peer line (for a 12-character peer id, whose
  source line reads `relay:<id>`: the two markers and the source line), plus the
  marker-word rewrite where it applies,
  and one guidance line of 197 characters and a newline per transcript that has
  a surviving peer line. Text that spells out the marker words is rewritten
  even without brackets. Stored
  exchanges from before this change are not rewritten.

## [4.9.1] - 2026-10-09 — Attribution cleanup

Same code as 4.9.0 with internal attribution references removed from
the shipped sources: comments and docstrings now describe the changes
as what they are, not who made them. One real fix included: the
`outcomes mark-test` CLI branch had drifted below the closing `finally`
(unreachable); it is a proper command branch again, and the vulture
whitelist covers the robustez library's public API so the dead-code
gate is green.

## [4.9.0] - 2026-10-09 — The catalog ships: honesty in the loop, robustez in the box

the complete audit series, ported: every fix, every closed loop, and
the robustez library — 21 stdlib-only modules — land together.

- **Agency**: model-emitted tool names are sanitized before the registry
  lookup ("host_health()" no longer dies as "unknown tool"); the skeptic
  consults contradictions before any shortcut (N>0 defeats safe-tool and
  fast-path), the gateway aborts on a 180 s deadline instead of burning
  seven calls, and trust now moves on settled outcomes only.
- **Outcomes**: `is_test` column with automatic migration and a
  `mark-test` CLI (test data hidden by default); `registrar` as a
  capture source; `unknown` as a resolve verdict (indeterminable is
  real); the act pipeline settles VERIFIED/CONTRADICTED into trust.
- **Hub**: `model-providers.json` is the single source of truth (the
  probe defaults derive from it); fallback consults the FailureGovernor
  before retrying PERMANENT errors; probe results cached by key hash;
  backoff jittered; `multi-fallback` validated; `known_types()`
  derived, not hardcoded.
- **Knowledge**: `compact(purge_tombstoned=True)` finally removes dead
  sources (the age-only sweep left them forever); `sensitivity`
  (secret|internal) with migration, backfill, and search excluding
  secrets by default; B1-B6 audit fixes in the store and vector
  backends.
- **Noosphere**: Ed25519 per-instance keys (0600) sign every publish;
  import verifies and TOFU-trusts (a changed key rejects to quarantine);
  legacy unsigned rows import with a warning.
- **Consent**: the wizard's flow fixed, consent reloads on mtime change
  at runtime (no restart), `--yolo` help corrected; the noosphere
  trial wraps foreign content in an untrusted envelope.
- **Squads**: the vote is recalculated after the LLM speaks (was a
  placebo), docstring synced, `_REASONABLE` implemented.
- **Dream**: `conscio dream [--dry-run]` is the front door to the
  distillation cycle (engine.dream existed; nothing called it).
- **Robustez** (new, `conscio/robustez/`): 21 stdlib-only modules
  ported from CopilotKit, openjev, hindsight and foreman — secret
  hygiene, history repair, retry backoff, defensive ingest, untrusted
  envelopes, connector normalization, single-flight, idempotent approval,
  anti-SSRF, failed-vs-unknown, defensive tool wrap, honest crash
  closing, typed decisions, logprob-driven judging, retractions,
  addressed doc ops, the 9 consolidation rules, 2-layer verification,
  fail-closed arbitration, a state ledger with leases, and 3-layer
  LLM retry with budgets. 70 tests.
- **Windows**: `conscio/filelock.py` replaces fcntl in the three
  runtime imports — `pip install conscio` works on Windows again
  (broken since 4.7.3).

## [4.8.2] - 2026-10-03 — The Promptor refines, and zcode sees the update

Three changes ship together: the Experts squad's Promptor stops grading
prompts and starts rewriting them, the plugin's marketplace entry finally
carries a version so the zcode auto-update can see new releases (it had
been stuck on 4.7.3), and a relay message to a peer that cannot be reached
is parked and reported as parked instead of as delivered.

### Changed — the Promptor is a prompt refiner (no longer a vote)

The Experts squad's `promptor` voice no longer evaluates prompts and no
longer votes. It rewrites: it receives a prompt and returns a
`refined_prompt` (the input restructured into Objective / Context /
Constraints / Output format sections) plus a short `changes` list. Every
substantive line is verbatim from the input; anything missing becomes an
explicit `[UNSPECIFIED — …]` marker inside the refined prompt — the
refiner never invents a fact and emits no verdict.

- **Mechanism:** voices carry a `voting` flag (default `true`). The
  Promptor sets `voting = false`, so `convene_squad` excludes it from
  `recommendation` and `votes_summary` while its payload still rides in
  `voices` with an empty `vote` — choosing a per-voice flag over a
  hardcoded name keeps the aggregation generic for future non-voting
  voices.
- **LLM path (`use_llm=true`):** the attached adapter rewrites the
  prompt; on any LLM failure the deterministic refinement is returned
  unchanged. The refiner never raises into a squad convene.
- **Minimal fragments, not whole sections:** when a constraint or a
  format is named inside a larger clause, the refined prompt quotes only
  the fragment that carries it (from the keyword, or the preposition
  right before it, to the end of the clause) — it no longer repeats the
  whole question or the whole context under every heading.
- **Limits are constraints:** "max 300 words", "under $5 per month", "at
  most 3 bullets", "limited to two pages", "máx. 200 palavras" land in
  Constraints. Ambiguous words (`under`, `up to`, `most`, `limited`, …)
  count only next to a number, so "explain it under the hood" is not a
  limit; currency, abbreviations (`max.`, `min.`) and accented
  Portuguese forms are recognised.
- **Keywords match whole words:** "notable"/"stable" no longer light
  `table`, "commonly" no longer lights `only`.
- **English first:** detection is tuned for English input and the
  section labels and gap markers are always English. Portuguese keywords
  are additive and chosen never to collide with English words, so
  English prompts cannot regress because of them.
- Consumers updated: `conscio_squad_experts` schema description,
  `engine.squad_experts` docstring, the MCP guide's Experts table, the
  index page, and the tests pinning the old evaluate-and-vote behavior.

### Fixed

- **zcode never offered a plugin update after 4.7.3.** zcode decides
  whether a plugin has an update by comparing the installed version with
  the marketplace entry's own `"version"` field, and reports "no update"
  when that field is missing — the `conscio` entry had none, so the
  catalog refreshed on every scan while the installed plugin stayed on
  4.7.3. The entry now carries the version, and
  `tests/test_marketplace_version.py` keeps four copies in lockstep: the
  marketplace entry, the shipped `plugin.json`, the `.mcp.json` uvx pin
  and `conscio.__version__`. `docs/RELEASING.md` step 1 lists all four.
- **A message to an unreachable peer was reported as sent.** A remote
  peer's bridge that refused the connection or timed out gave the same
  answer as one that rejected the message, and `conscio_relay send`
  returned `ok` for a message that only sat in this host's spool.
  The transport now tells ACCEPTED, REJECTED and UNREACHABLE apart. A
  bridge that answers "no" still fails the send; a peer that does not
  answer gets the message parked in this host's spool for it to pull,
  and `send` returns a `warning` naming the peer and the URL that did not
  answer. `broadcast` carries the same warning on that peer's `sent`
  entry — before, the fan-out listed only an id, which reads as "it
  arrived".

## [4.8.1] - 2026-10-03 — Awake stops paying to confirm that nothing happened

A field run of Awake Mode drained its provider quota: the maintenance goal
re-proposed `host_health` on every heartbeat (~300 LLM calls/day to re-confirm
"all normal", measured on the field ledger), a 429 storm cascaded through every
gateway tier, and the ledger recorded the failures with an empty `error`. This
patch caps the call volume, makes the gateway stop on rate limits, and fixes the
smaller defects the same report and the follow-up audit surfaced. No schema
change: the ledger gains no column, so existing databases open unchanged.

### Fixed — Awake Mode call volume (`conscio/awake/calibration.py`)

- **Maintenance cooldown.** The `daemon_check` maintenance goal expires after
  its act and is regenerated only after `MAINTENANCE_COOLDOWN_MIN = 60` minutes,
  read from the action ledger (the last attempt for that goal fingerprint), so
  the cooldown survives daemon restarts. The reflect cycle still runs on every
  heartbeat; only the LLM-backed act is gated.
- **One maintenance cycle per heartbeat.** When the maintenance goal is the only
  active goal, the loop runs it once and stops (`stopped: "maintenance_cycle_cap"`)
  instead of repeating it for the whole `max_cycles` budget. A failed attempt
  still counts as the one cycle; a heartbeat that also holds another goal is
  never capped.
- **Rolling 24h attempt ceiling.** `DAILY_LLM_CEILING = 120` act attempts by the
  autonomous loop per rolling 24h window (`tier != 'host'`, so host-approved
  acts never consume it). Failed attempts count whatever their token count: a
  429 storm writes `tokens = 0` rows and still burns quota. When the ceiling
  trips, awake degrades to perceive + reflect, emits the trip on the event bus,
  and the heartbeat's `last_run.stopped` reads `daily_cost_ceiling`.
- **No active goals is IDLE, not a failure.** A heartbeat with no executable goal
  returns `ActStatus.IDLE` (`stopped: "idle"`); it no longer feeds the failure-rate brake, which
  used to stop a healthy idle daemon after a few heartbeats. The IDLE break runs
  after dream housekeeping, so an idle daemon still prunes its ledgers.

### Fixed — Gateway failure handling (`conscio/agency/`)

- **Typed HTTP status.** HTTP errors from inference backends raise
  `AdapterHTTPError` (a subclass of `AdapterBadResponse`) carrying `status`.
  `FailureGovernor.classify` maps 429 → `RATE_LIMIT`, 401/403 → `PERMANENT`,
  5xx → `PROVIDER_OUTAGE`, any other status → `MALFORMED_STREAM`.
- **Fast-fail on rate limit and outage.** On `RATE_LIMIT` or `PROVIDER_OUTAGE`
  the gateway stops instead of falling back to a lower tier: every tier calls
  the same provider, so the fallback only repeated the 429. `TIMEOUT` still
  falls through (local grammar decoding can be slow and T3 may succeed).
- **Failure reason in the ledger.** Failed act rows persist the reason in the
  existing `error` column (`gateway: …`, `decode failed: …`) instead of `''`.
- **Tool-name normalization.** A proposed tool name is stripped of whitespace,
  wrapping quotes/backticks and a trailing `()` before lookup (`host_health()`
  resolves to `host_health`); no lowercasing and no fuzzy matching.
- **Instructions without value slots.** The JSON and key-value format
  instructions describe each field in prose instead of a `"<tool name>"`
  placeholder the model echoed back verbatim; tool names are listed sorted, and
  the dead instruction constants were removed.

### Fixed — Recall and council

- **`conscio_recall_observations` session scope.** The default `scope="session"`
  filtered on the MCP server's own session id, which no capture hook ever
  writes, so it silently matched nothing. It now resolves the session in order:
  an explicit `session_id` (exposed in the tool schema), the session the
  platform wired into the engine, the most recent session recorded for the
  project (the current repository by default) and, when no `project` was
  given, the most recent session among observations recorded without one. If
  none exists it answers `INVALID_PARAMS` saying so. The project path is
  canonicalized (`~` expanded and, when the path exists, resolved to the
  enclosing repository root) so a subdirectory or a tilde path matches the
  stored project.
- **Council trait negation.** A post-trigger absence predicate ("backups are
  missing") is consumed by the trigger it negates and can no longer also act as
  a pre-trigger negator for a later trigger in the same sentence.

### Security and hygiene

- **Bandit HIGH findings: 3 → 0.** The two non-security `sha1` digests (short
  ids in `integrations/neurata.py` and `outcomes.py`) pass
  `usedforsecurity=False`; the relay reactor's `shell=True` call
  runs the operator's own notify pipeline with the payload on stdin, never
  interpolated, and carries a `# nosec B602` annotation that says so.
- **Dead code removed.** `OutputGateway` loses the unused `_failure_gov`
  attribute and `failure_governor` parameter, and the vulture whitelist entry
  that hid them.
- **Internal plans out of the repo and the site.** The v4.5 relay-halls
  implementation plans (`docs/plans/`) are no longer tracked or published on
  the docs site; `.gitignore` and mkdocs `exclude_docs` now cover them, along
  with local per-agent harness files.
- **`uv.lock` back in sync.** The lockfile was missing the `build` dev
  dependency that `pyproject.toml` has declared since v4.0.0, so
  `uv lock --check` failed on a clean checkout.

## [4.8.0] - 2026-09-27 — The space survives, the machine has a board, the council can be measured

This release decouples agent storage from disposable plugin paths into durable,
host-bound spaces (`~/.conscio/instances/<slug>`), introduces a machine-level
ambient task board swept by the relay reactor, and delivers a calibration harness
with an opt-in typed decision judge for the four-voice council.

### Added — Durable space (v4.8 S1)

Decouples agent state from disposable plugin directories (which are wiped on
updates) by binding spaces per host identity under `~/.conscio/instances/<slug>`.
Existing plugin-bound spaces remain untouched until migrated; fresh installations
mint into durable space directly.

- **Pure space resolver (`conscio/installer/durable.py`).** `resolve_space(storage, env)`
  classifies the environment across states B0–B6 and migration locks without
  side effects (`repair_pointer=True` signals the caller to create or update the
  pointer):
  - **B0 (Legacy):** unmigrated plugin space; prints stderr announcement to run
    `conscio space migrate` and uses the legacy path byte-for-byte.
  - **B1 (Bound):** valid `space-pointer.json` pointing to an existing durable
    target; follows the pointer.
  - **B2 (Adopted):** plugin directory wiped without local identity, but durable
    space exists; adopts the durable space (`repair_pointer=True`) and warns to
    re-arm the relay reactor if `migrated-from.json` tombstone is present.
  - **B3 (Conflict / Divergence):** two copies found (plugin and durable);
    refuses boot with a message distinguishing identical IDs (copies may have
    diverged) from distinct IDs (identity conflict).
  - **B4 (Residual evidence):** previous identity evidence found (tombstone or
    local relay card) but no live space exists; refuses boot without minting
    silently. Fails closed with an explicit error if the relay directory cannot
    be read.
  - **B5 (Dangling pointer):** pointer exists but target is missing; refuses
    boot.
  - **B6 (Fresh mint):** neither space nor evidence exists; mints into durable
    space under exclusive flock with `repair_pointer=True`.
- **Pointer minting with exclusive flock (`conscio/installer/spaces.py`).**
  Concurrent boots serialize via an exclusive `flock` on
  `~/.conscio/instances/.minting-<slug>` (5 s timeout) with a mandatory re-read of
  `instance.json` upon acquisition to prevent ID divergence. Degrades safely with
  a warning on filesystems without full lock support (`ENOLCK` / `EOPNOTSUPP`).
- **Refusal markers (`space-refused.json`).** When `target is None`
  (B3/B4/B5/lock), the server writes an atomic `space-refused.json` marker in the
  plugin data directory and exits 2 without touching storage or minting. Cleared
  automatically upon successful resolution or migration.
- **Stdlib hooks cascade ("when in doubt, do not write").** Pure stdlib hooks
  (`deepminer`, `obsstore`, `honesty`, `wake`) run in isolated processes and
  evaluate files locally: pointer → migration lock → refusal marker → legacy B0
  → silent exit 0. Hooks never block agent turns.
- **Atomic migration command (`conscio space migrate`).** Migrates legacy
  plugin-bound spaces to durable instances via 8 strict atomic steps:
  1. acquire `.migrating-<slug>` lock;
  2. create timestamped backup in `~/.conscio/backups/pre-migrate-*` (keeps 2
     generations);
  3. move content of `space/` while preserving the folder;
  4. write `migrated-from.json` tombstone in durable root;
  5. atomically write `space-pointer.json` in plugin directory;
  6. remove `space-refused.json`;
  7. release migration lock;
  8. print regenerated systemd user unit definitions for the durable path.
  Protected by two pre-flight gates: process-zero (inspects `/proc/*/cmdline`,
  checking launcher names and open file descriptors to safely exempt parent
  shells while blocking active legacy processes) and quiet-minutes (verifies no
  file modifications within `--quiet-minutes`). Supports idempotent item-by-item
  resumption with tree and file equality checks.
- **Space checks in `relay doctor` (D1–D5).** Read-only
  diagnostics:
  - D1: lists orphan spaces in `instances/` (ignoring hidden dotfiles and lock
    files).
  - D2: flags downgrade ghosts and suggests `conscio relay forget`.
  - D3: identifies orphan `migrated-from.json` tombstones.
  - D4: reports deferred migrations with active process PIDs.
  - D5: detects stale migration locks with dead PIDs and suggests resuming via
    `conscio space migrate --slug <slug>` (never deletes automatically).
  - Lists active `space-refused.json` refusal markers with state and age.

### Added — Council calibration (v4.8)

A calibration round for the four-voice council: an opt-in judge, trait-
sharpened deterministic votes, a readiness gate, and an offline
benchmark. The voices' contract — they never call an LLM or an
attached adapter — is intact; the votes now also read a 9-trait
extraction of the question text, and the new result fields are
additive.

- **Optional council judge (`conscio/judge.py`).** One canonical
  decision question, answered by *your* typed decision API through the
  shared `decision_adapter` transport (config: an empty `judge`
  marker block plus a `decision_adapter` block — see `USAGE.md`). The
  judge is off unless configured, and no env var alone turns it on.
  Any failure is a status string, never an exception: `ok`, `off`,
  `no_key`, `bad_config`, `no_adapter`, `timeout`, `network`,
  `http_<code>`, `malformed`, `internal_error` — the last two mark the
  judge boundary: a response that fails validation, or an unexpected
  error, is logged and the council falls back to deterministic mode.
  Only the council's `question`,
  `context` and, when present, `options` leave the machine.
- **Trait-sharpened deterministic votes.** All four voices stay
  deterministic (the pinned contract: they never call an adapter) and
  now also read a 9-trait extraction of the question text (English
  only — see the limitation in `USAGE.md`). The per-voice weight
  table in `conscio/gates.py` is commented with the dev round that
  produced each value.
- **Readiness gate.** A `proceed` only leaves the council when the
  engine is ready — not in `action_lockdown`, not in a critical
  metabolic state, and, when a coherence score exists, coherence ≥
  0.5. Not ready ⇒ lowered to `hold`, reasons in `gate_reason`; the
  gate never promotes. New additive result fields: `mode`,
  `judge_status`, `gate_reason`, and the `judge` report in judged
  mode.
- **Calibration bench + relabel tool.** An offline harness
  (`tests/test_council_calibration.py` + `tests/council_bench.py`)
  measures agreement with the frozen judge labels — Cohen's kappa
  plus a confusion matrix, per origin — on a 114-case corpus
  (61 dev + 53 heldout, hash-pinned in
  `tests/fixtures/council_bench/MANIFEST.json`). Tuning never reads
  the heldout half; only the harness and the relabel tool open it.
  `scripts/council_bench_relabel.py`
  re-labels the heldout against a live judge and reports drift
  without writing to the fixture. The harness prints its headline
  literally as agreement with the judge labels, not ground-truth
  correctness.
- **Docs.** The optional judge, its config keys, statuses, result
  fields, the gate, and the English-only limitation are documented in
  `USAGE.md` (root and packaged copies); the `conscio_council` entry
  in `docs/guides/mcp.md` now mentions the judge.

### Added — Ambient: one task board per machine (v4.8 S3)

One task board per relay root (`<relay_root>/ambient/board.db`, SQLite/WAL,
`user_version=1`, `busy_timeout=5000`), swept by the relay reactor's own tick —
no new daemon. All four surfaces resolve the same board (invariant I1): the
`conscio_board` MCP tool, the `conscio ambient` CLI, the ambient node, and the
doctor.

- **`conscio_board` MCP tool + `conscio ambient` CLI.** The board's write
  surface: `task {propose,create,assign,list,show,claim,renew,submit,review,
  release,block,cancel}`, `orchestrate {acquire,renew,release}`, `status`,
  `report`, `doctor`, and `wake <id> --dry-run`. The MCP tool is a single
  `conscio_board` dispatch; the actor is always the server's own identity —
  there is no `as=` argument.
- **The ambient node rides the reactor tick.** While enabled it notices
  assigned work over the relay (a `task_dispatch` carrying only the task id),
  re-notifies a stalled reviewer on a cap, and — through the connector gate —
  may wake a non-live agent. A broken `conscio.ambient` package costs the node
  and never a relay delivery.
- **Off by default.** Without the `<relay_root>/ambient/enabled` flag file the
  node gives its sweep back and touches nothing (`conscio ambient enable`
  creates it). The board and CLI keep working while disabled.
- **`board.propose` travels over the relay.** The one board write a remote
  machine may perform: a peer asks for work and it lands as a `proposed` task
  with `creator = sender` and `origin = <message id>` (a redelivery dedupes on
  `origin`). It is a reserved type the generic relay refuses; only
  `conscio_board op=propose to=<peer>` sends it.
- **Wake registry with a zero default budget.** `<relay_root>/ambient/agents.json`
  names the connectors a machine may use; every agent's `wake_budget_per_day`
  defaults to **0**, so nobody is woken until the owner opts them in.
- **The `claude-bg` connector.** The one connector in this release. A wake
  runs `claude --bg [--model M] <prompt>` inside its own
  `systemd-run --user --scope`, so the session outlives a reactor restart; its
  output goes to temporary files, stdin is `/dev/null`, and the call times out
  after 60 s. The session id is read from the `backgrounded · <id>` line. A
  spawn that exits 0 with an id is a success; otherwise a `429`/rate-limit
  message is recorded as `rate_limited` and anything else as `spawn_error`.
  Liveness reads `claude agents --json`: `working` is live; `done`, `failed` or
  a session missing from the list is not; `blocked`, an unrecognised state, a
  non-zero exit or output that is not the known JSON shape is *unknown* — and
  unknown never wakes. A failed `claude stop` is logged and the session is
  still recorded as stopped. The wake environment is built from scratch and now carries
  `XDG_RUNTIME_DIR` alongside `PATH`, `HOME` and `LANG` (`systemd-run --user`
  needs it).
- **`doctor` reports the machine side too:** `units:` (the
  `conscio-relay-reactor*` user units) and `claude:` (`claude --version`). A
  command that fails reads `unknown (…)`; the doctor never raises.

### Changed

- **Universal observation retention cap raised to 3 GB (commit `0dcdff0`).** The
  observation store retention cap is increased from 2 GB to 3 GB across all
  producers (`conscio/obsstore.py` default `max_bytes`, the vendored copy in
  Claude Code assets, and the `RETENTION_BYTES` constant in
  `conscio_deepminer.py`). Retention age remains unchanged at 30 days.

### Fixed

- **Host identity fallback keys demoted to last resort (commit `d98a9ee`).**
  `ZCODE_FALLBACK` and `ANTIGRAVITY_FALLBACK` keys no longer override
  plugin-scoped primary signals when processes inherit ambient environment
  variables from host IDE sessions (such as Claude or Hermes running inside
  ZCode). Evaluation order is now: ZCode primary → Antigravity primary → Claude
  → Hermes → OpenCode → ZCode fallback → Antigravity fallback → none.
- **Space migration and resolver fixes:**
  - Upfront plugin pointer validation: `conscio space migrate` validates
    pointer resolution before any destructive step or writing tombstones,
    exiting 3 cleanly if the legacy space is not plugin-bound (`a859957`).
  - Restored observatory CLI routing: restored `conscio observatory` dispatch
    block in `cli.py` that was displaced during space CLI addition (`32a6f88`).
  - Ancestor process chain filtering: migration process-zero gate inspects open
    file descriptors and launcher names (`bash`, `sh`, `dash`, `zsh`, `fish`,
    `env`, `timeout`, `nohup`), allowing shell wrapper invocations without
    false-positive blocks (`08affe5`, `4195846`).
  - Quiet minutes logging: quiet minutes check is only logged when
    `quiet_minutes > 0` (`4c8f05b`).
  - Resumption on stale lock: doctor suggests `conscio space migrate --slug
    <slug>` resumption rather than manual `rm` when encountering stale locks
    (`0ac7d81`).
  - Plugin-bound refusal cleanup: marker cleanup only touches subpaths for
    plugin-bound storage (`1b2a3fb`).
  - Resolver slug and runtime consistency: server uses resolved slug and
    runtime for pointer repair and minting locks (`58cd4e2`).
  - Skip space resolution without `--storage`: MCP server skips durable space
    resolution when `--storage` is omitted (`51cf0c5`).
  - Remote card handling in B4: skip remote relay cards when checking local
    residual evidence; report corrupt `instance.json` as unreadable instead of
    crashing (`5015843`).
  - Closed B4 refusal on directory read error: fail closed with clear refusal
    message if `directory.peers()` errors during evidence lookup (`d622b3e`).
  - Non-blocking flock fallback: warn on `ENOLCK` or `EOPNOTSUPP` during minting
    lock on filesystems lacking lock support (`4fad1d7`).
  - Resumption tree comparison: item-by-item migration resumption verifies tree
    and file equality checks (`f4ea2cb`).
  - Variable expansion in known dirs: ignore unexpanded variables and relative
    paths in known plugin data dirs (`97adfbd`).
  - Typed resolved slug variable: explicit typing of resolved slug variable in
    migrate command (`d47fbdc`).
- **Ambient reactor and decision adapter fixes:**
  - Reactor survives broken ambient package at boot (`2ac2183`).
  - SQLite WAL journal mode retry on busy during board node connection
    (`0417e4b`).
  - Connector spawn prioritizes exit code over rate limit warning, and stop
    raises RuntimeError on non-zero exit (`35df025`).
  - Decision adapter transport enforces ASCII `api_key`, strict key resolution
    from environment, and suppresses `__context__` leaks on network exceptions
    (`b1e6ce1`, `ce736fc`, `436e86f`).

### Provisional constants (to be calibrated)
Seven constants in `conscio/ambient/node.py` are provisional; the values are
unchanged and their calibration is deferred to the next patch, together with
probe S4:
- **Admission gate (spec §7.3):** `WAKE_FLOOR_MB=1500`,
  `LOAD1_DELTA_TOLERANCE=1.5`, `ADMISSION_WINDOW=36`, `ADMISSION_MAX_AGE_S=360`.
  Probe S3 measured a single `claude --bg` wake once: a peak RSS of 917 MB for
  the whole process tree, under the 1500 MB floor. Its `load1` reading was taken
  with other agents running and cannot calibrate `LOAD1_DELTA_TOLERANCE`.
- **No associated probe (spec §7.4):** `WAKE_GRACE_S=600`, `RENOTIFY_MAX=3`.
- **`MAX_CONCURRENT_WAKES=1`:** probe S4 (two simultaneous wakes) did not run,
  so it stays at 1.

### Tests
The full suite was run one test file per process (359 files). Measured at
close: **4708 tests across 359 files — 4703 passed, 2 xfailed, 3 skipped;
0 failures, 0 collection errors.** The two xfails are documented limits: the
council calibration baseline sits below the acceptance criterion, and the trait
extractor leaves a second mitigator unlit when an absence word sits just before
it in the same sentence (the conservative side). Two tests check that a
shipped file is tracked by git (`test_cc_materialize`, `test_plugin_hook_paths`);
they fail by design outside a checkout, so they were run in the git worktree. The
five `guard`/`contract`/`invariant`/`no_` suites
(`test_agency_contracts`, `test_agency_no_network`, `test_assets_no_phantom_tools`,
`test_durable_guards`, `test_mcp_dispatch_contract` — 41 tests) were run
nominally and pass.

## [4.7.3] - 2026-09-24 — The doctor asks the process, not the disk

Found by the post-update test of 4.7.2 (2026-09-24): 4 of the 7
restart warnings from `relay doctor` were false, the answer changed with the
directory the doctor ran from, and a reactor running code from 09-22 was not
listed at all.

### Fixed
- **`relay doctor` asks the interpreter the process actually runs.** The
  version probe used `/proc/<pid>/exe`, the symlink-resolved base interpreter,
  which does not see the venv (uv tool, uvx archive, `.venv`). It now invokes
  `cmdline[0]` (resolved on the process's own `PATH`) and reproduces that
  process's `sys.path[0]`, `PYTHON*` env and `-I`/`-P` flags. The doctor's own
  `PYTHONPATH` and cwd no longer leak into the answer.
- **The dist-info fallback stops at the process's own install.** For a Python
  executable, the parent directories are the base interpreter's install
  (under uv they reached `~/.local` and an unrelated dist-info), so only path
  arguments are walked now. This also covers an interpreter replaced on
  disk (`(deleted)`). Editable dist-infos are skipped: their `Version` is
  the install-time one, not the loaded code (measured: 4.7.1 and 3.8.2 for
  processes loading 4.7.2).
- **A wrapper process is no longer judged by the disk.** When the interpreter
  answered that conscio is not importable there (a watchdog or launcher, not
  Conscio), the doctor now skips the process — a reachable dist-info can no
  longer resurrect it as stale.

### Added
- **`relay doctor` flags a process older than its code on disk.** An
  in-place upgrade or an editable repo after a bump leaves the disk at the
  new version while the process runs the old one. The disk version check
  missed it. The doctor now compares the process start (`btime` + field 22 of
  `/proc/<pid>/stat`) with the mtime of the module it would import, with 2 s
  slack, and says `iniciou <data>, antes do codigo que carregaria hoje`.
  Entries carry `reason` (`older_version` | `code_newer_than_process`).

### Known limitation
- A wrapper whose own venv also has conscio installed is still listed. The
  interpreter truthfully answers "importable" and the cmdline carries
  `conscio-mcp` after `--` (measured: the Hermes `mcp_stdio_watchdog.py`,
  whose venv has 4.7.2). Its child is judged on its own. Planned for v4.8.

---

## [4.7.2] - 2026-09-24 — Mail that nobody reads is now visible

Patch from the relay message audit of 2026-09-24 (Hermes, Antigravity,
zcode, Claude): messages were parked for days with nobody knowing, and the
tool meant to answer "why doesn't X answer" hung instead.

### Fixed

- **`relay doctor` executed arbitrary binaries.** The version probe ran
  `<exe> -c "import conscio; ..."` for EVERY process in /proc, before even
  checking whether it was Conscio. zcode, antigravity and gnome-keyring-daemon
  were spawned with `-c`, forking daemons outlived the 5s kill (9 stray
  processes measured), and doctor hung for minutes. Only Conscio processes
  are inspected now, and only Python interpreters are probed (for `claude`,
  `-c` is `--continue`). Deleted binaries are never executed.
- **Broadcast fed dead peers.** A card silent for 20 days still received
  every broadcast. Local peers silent past 3 days are skipped and listed in
  the new `skipped` field. Paired remotes are never judged: their age is
  the pairing time.
- **Direct send to a dormant peer said only "ok".** It still delivers (the
  sender named the peer), but now returns a `warning` with how long it has
  been silent.
- **`directory.prune` never ran in production.** It existed and was
  tested, but nothing called it. It now runs on the send path with the rest
  of retention, never collects a paired remote, and re-reads the card
  right before deleting it (an agent that came back is not collected).
- **Phantom space from an unsubstituted plugin variable.** Codex installed
  the Claude Code plugin and ran its `.mcp.json` verbatim: it does not
  substitute `${CLAUDE_PLUGIN_DATA}`, so `conscio-mcp` received the literal
  string and created a `${CLAUDE_PLUGIN_DATA}/space` directory relative to
  its working directory — inside the repo, untracked, one `git add .` away
  from committing a database. `conscio-mcp` now refuses a `--storage` that
  still contains `${VAR}` or `$VAR`: it exits 2, names the variable, and
  creates nothing. Hosts that substitute the variable (Claude Code, zcode)
  are unaffected.

### Added

- **`relay doctor` reports mailboxes.** For each local agent: unconsumed
  messages, the oldest one's age, by sender; messages parked in the spool;
  DORMANT state. It also warns about spools with mail but no card (nobody
  will ingest them). Read-only: `mailbox.waiting` opens the db with
  `mode=ro`, never creates a schema, never quarantines.

### Changed

- `relay_broadcast` returns `skipped` alongside `sent`/`errors`.

---

## [4.7.1] - 2026-09-23 — The audit lands; the loop closes

Post-ship audit round (hostile, by the Gemini executor and verified by the
orchestrator): 14 findings, 12 fixed, 2 routed to the roadmap. Everything
below is measured against the live codebase.

### Added

- **Decision-outcome CLI — the calibration loop closes.** `conscio outcomes
  list` and `conscio outcomes resolve <ref> <outcome> --evidence ...`
  attach the real outcome to captured decisions. Before this, every council
  capture stayed pending forever — nothing in production could resolve
  them, making measured calibration unreachable outside tests (the orphan
  defect: tests proved the method worked; nothing proved a production
  path called it). Ghost resolves and invalid outcomes are visible errors.

- **Host identity derived from environment presence.** When neither the
  `--identity-*` flags nor the env vars are set, the server now knows its
  host from the PRESENCE of host-specific environment keys (ZCode,
  Antigravity, Claude Code, Hermes, OpenCode). The golden rule, born from
  a live audit that found shell tokens in a server's environ: detection
  reads key NAMES only — values are never read. No recognizable signal
  means empty identity with `source=none` (the v4.7 absence contract —
  never a guess). Family derives strictly from the model name; no forced
  fallbacks. Final precedence: CLI flag > env var > host derivation > empty.
- **`CONSCIO_IDENTITY_MODEL` / `_FAMILIA` / `_RUNTIME` / `_PAPEL` env
  vars** — per-host identity for hosts that cannot override MCP args
  (plugin-shipped configs). Precedence: CLI flag > env var > empty. Without
  them, a server boot republishes the card with explicit empty strings and
  wipes the identity an agent published by hand.

### Fixed

- **Native embedding failure is no longer silent.** A bare `pip install
  conscio` without `sentence-transformers` had semantic recall off with
  only a debug-level log. Now: WARNING naming the remedy (install the
  package or opt into a daemon via `CONSCIO_EMBED_BACKEND`).
- **Coherence epistemic score honors the None contract.** Cold start
  (calibration `None`) was a `TypeError` swallowed by a bare `except`;
  it is now an explicit branch — absence is a contract, not an exception
  to mask.
- **`conscio/USAGE.md` resynced from the root** — the packaged copy had
  drifted (297 vs 580 lines).

### Fixed (bug-hunt round)

- **Evaluate Clarity no longer inflates on a broken detector.** The
  contradiction counter's `except: pass` silently reported a clean score
  when the world read failed; the failure now logs and the axis reports
  the count as UNMEASURED.
- **HNSW signature metadata opens with busy_timeout** — concurrent agents
  validating the vector signature no longer die on `database is locked`.
- **Relay token and tick cursor writes are atomic** (tmp+rename) — a crash
  mid-write can no longer leave a truncated token or a torn cursor that
  silently re-ingests the window.

### Changed (docs — the standing rigor rule)

- **CONTRIBUTING.md rewritten against measured truth:** one test file per
  process (the old `pytest tests/ -q` OOMs), test counts re-measured per
  release instead of frozen numbers, pyright (not mypy), line length 100,
  the ConfidenceValue contract, native-first embeddings, and the
  fake-module-in-`sys.modules` pattern for optional dependencies.
- **USAGE.md:** 8 console scripts (reactor + relay-bridge were missing);
  native-first embedding policy (the fallback-chain text was stale);
  storage defaults corrected (library default vs the CLI's live-space
  resolution; `$HERMES_HOME` is legacy).
- **Docs speak spaces, not internal filenames.** Storage sections describe
  the space — one directory per agent host, one file per concern — and no
  longer cite internal database filenames.
- **docs/roadmap.md** extended to 4.7.0 with the measured suite count and
  a candidate-directions section distilled from the idea banks (durable
  shadow receipts, execution verification, provenance chain, distributed
  consensus, per-runtime evidence producers, decision-model support).

---

## [4.7.0] - 2026-09-23 — Calibration you can trust

Every confidence-like number the framework emits now carries its nature, and
the numbers that only looked like probabilities are gone. The reference is
Laya/judge — typed decisions, proper scoring rules, calibration against
outcomes — adapted into a local-first, deterministic framework. No Kaggle
fine-tune, no external API in the runtime.

### Changed

- **`MetaCognition.calibration_score()` no longer fabricates a prior.** The
  old `1 - abs(E[C] - E[Y])` macro-distance called a confident-wrong agent
  "perfectly calibrated" when mean confidence equaled accuracy. It is now a
  compatibility projection: `None` below `MIN_CALIBRATION_SAMPLES`, otherwise
  `1 - ECE` (5 equal-width bins). `calibration()` returns the full
  `ConfidenceValue` (category, value, samples, metric).

- **Confidence is multi-categoría.** `ConfidenceValue` (new
  `conscio/calibration.py`) freezes four tiers: `none` (absence — value is
  `None`, never a fabricated prior), `asserted` (declared deterministic
  heuristic), `derived` (posterior over observed data), `measured` (ECE/Brier
  against ground truth, samples + metric required). `as_gate_input()` raises
  on `none` — branch on the category, do not guess. ECE/Brier carry
  `lower_is_better=True`; `accuracy` does not.

- **The council separates agreement from recommendation.** `agreement` is
  `1 - normalized_entropy(vote_counts)` — four unanimous vetoes now read as
  agreement 1.0 with a `veto` recommendation (the old table called it 0.1,
  "disagreement"). `consensus_strength` survives as a deprecated alias.

- **Coherence cold start is honest.** The confidence field carries
  `ConfidenceValue` — `none` when evidence is insufficient. The `0.85`
  default survives only in the legacy scalar projection that no gate reads;
  the `unmeasured` mechanism is preserved.

### Fixed

- **The act fast-path no longer launders global calibration into per-action
  safety.** A globally "perfect" agent used to auto-pass tools it had never
  run. Safety now comes from a per-tool Beta(1,1) posterior over the tool's
  own ledger outcomes (`p = (1+successes)/(2+attempts)`, derived, samples
  exposed); zero attempts is `none` and never auto-executes.
  `AuditVerdict.confidence` is `float | None` — absence carries no number.

- **Cold-start consumers of `calibration_score()` no longer crash or guess.**
  `TrustMatrix.autonomy_level` (None >= 0.6 TypeError), `max_action_retries`
  (int * None) and `fast_path_ok()` now treat absence as no-earned-trust:
  autonomy stays L1, retries keep the warmup floor, the bypass gate fails.

- **bench sabotage calibration treats `None` confidence as full suspicion.**

### Added

- **Outcome store (P1 ground truth):** append-only `decision_outcomes` with
  provenance — `source` (council/evaluate/squad/coherence), `decision_ref`
  (unique, idempotent), immutable `snapshot`, `outcome`
  (pending/success/failure/reverted/false_positive), `outcome_ts`,
  `evidence_ref`. The engine wires it and the council captures every decision
  best-effort; verdicts arrive via `resolve()` when the real outcome is known.
  Pending is never a failure; a ghost resolve is visible, not silent.
  Temperature-refit (Laya-style `T(task_type, option_count)`) is deliberately
  deferred until this store accumulates held-out outcomes.

- **Vector-space signature:** `{backend, model, dimension, version}` persisted
  on first write and validated before ingest/query — mixed-model signatures
  are rejected before they corrupt recall.

### Changed (embeddings)

- **Embeddings are native-only by default.** `EmbeddingProvider` no longer
  probes Ollama/LM Studio on boot: unset `CONSCIO_EMBED_BACKEND` means
  `sentence_transformers` in-process, zero network probes, and an explicit
  failure when native is unavailable — never a silent daemon takeover.
  `CONSCIO_EMBED_BACKEND=ollama|openai` opts into a daemon; `auto` is the
  legacy fallback chain with a WARNING naming the selected backend.
  `semantic.py` uses the same factory instead of instantiating `OllamaEmbedder`
  directly.

---

## [4.6.8] - 2026-09-22 — The council keeps its word; the card survives the writer that doesn't know

Two production-measured contracts land together. First, the council was
always *meant* to be deterministic — the critic's automatic LLM path made an
attached adapter alter votes and made LLM availability a de-facto
prerequisite for the 4th voice. Second, `publish_self` rebuilt the relay
card from scratch on every republish: one blind call from the heartbeat
writer erased identity fields, reverted capabilities to the parameter
default, and dropped any key this version doesn't know — three erasure
classes, measured against the published 4.6.7 artifact.

### Changed

- **Council is deterministic by contract.** The critic voice never consults
  an LLM adapter; `conscio.gates._get_adapter` removed as dead code. Proof:
  an `ExplodingAdapter` attached to an awake engine — any adapter call fails
  `test_council_never_calls_llm_adapter` — plus a live-engine test that runs
  `eng.council()` end-to-end through the ModeRouter in all four output modes.
  Optional LLM analysis remains available in squads via `use_llm=True`;
  the council never calls it.

- **`publish_self` is now a sentinel read-modify-write.** `None` (the new
  default) means "I don't know — preserve"; an explicit non-None value means
  "I know — write". The new card is born from the old one, so keys this
  version doesn't know survive by construction, not by nominal list. This
  subsumes the two ad-hoc rules (the halls loop and the space `herdado`
  block) into one: who doesn't pass, doesn't touch. Space keeps its 4.6.7
  precedence — explicit wins, blind inherits.

- **The blind writer writes `None`, not `""`.** The reactor — the heartbeat
  writer this fix exists for — converted a missing db identity to `""`
  *before* calling `publish_self`, and an empty string is non-None, so the
  sentinel let it through and the erasure continued for the real production
  case. Reactors now pass `None` when the db doesn't know a field; the
  server passes `space=None` when it has no storage to resolve.

### Added

- **`conscio relay doctor` warns about stale live processes.** After an
  upgrade, any long-running process still on the old version keeps writing
  cards with old rules (empty strings, no sentinel) and can erase fields the
  new version introduced. The doctor scans `/proc` for live Conscio
  processes, resolves the running version three ways (`--report-version` flag,
  `uvx --from conscio==` pin, venv dist-info walk), and prints an actionable
  warning per stale process. Measured live on this machine: it found five
  survivors of the last reboot running 4.5.0 against an installed 4.6.7.

### Docs

- Council docs swept against the code: 4-voice deterministic everywhere.
  The "Optional LLM Critic" sentence (a double lie — four voices, and no LLM)
  removed from `docs/guides/mcp.md`; the surface-mode table `ultra` row
  corrected; USAGE heuristic table 3→4; architecture guide 3→4; the stale
  `gates.py` docstring that still promised "No LLM calls except
  council.critic" fixed to state the actual contract.

---

## [4.6.7] - 2026-09-21 — The CLI learns where the live space is

The package never knew where the live space was. Hooks only got it right because
Claude Code injects `--storage "${CLAUDE_PLUGIN_DATA}/space"` into every line of
`hooks.json` — measured: zero references to `plugins/data` or
`CLAUDE_PLUGIN_ROOT` exist anywhere in `conscio/**/*.py`. That correctness was
borrowed from the host and did not survive a bare shell, so everything a person
typed fell through to the neutral default and answered, confidently, about a
space nobody runs.

Measured before and after on the same fixture:

| | before | after |
|---|---|---|
| `conscio relay quarantine` | `total: 0` | `total: 1` |
| db embedded in the unit `relay service` prints | the home's | the live space |
| `conscio capabilities` | names the default | names the live space |

### Added

- **`conscio.space.resolve_live_space()` — one resolver**, four declared rungs:
  `--storage`, `CONSCIO_SPACE`, the directory card, then the neutral default,
  which is no longer invisible because provenance returns with the path. It
  lives in its own module because reading a card from `noosphere/paths.py` would
  close an import cycle through `liaison.directory → agents → mailbox`.

- **`space` on the directory card**: the agent that holds a space publishes
  where it is. Only the MCP server writes it — the reactor, the card's other
  writer, has no access to a space and so cannot publish a wrong one.

- **`--storage` on `relay quarantine`, `relay service`, `tick`, `watcher` and
  `reactor`**, which had only `--liaison-db`.

- **`conscio relay forget <id>`** — retire a peer's address from this machine's
  directory. A card can outlive whatever published it, and `directory.forget`
  had no way for an operator to reach it, so the remedy was editing JSON by
  hand. It touches neither the space nor the identity, and an agent that is
  merely idle republishes on its next heartbeat: it cannot silence a live peer,
  only retire a dead one.

- **A guard over `assets/commands/*.md`**: no shipped command may consume a
  `$CONSCIO_*` variable, because nothing sets one for a slash command.

### Fixed

- **`/conscio:awake` ran `conscio daemon --storage "$CONSCIO_SPACE"`, and
  nothing in the repository ever set that variable.** Every link measured: the
  flag expanded empty; `installer/binding.py` waves an empty storage through as
  *"default storage; nothing to validate"*; the engine falls to its own default
  and `mkdir`s it; `daemon.py` then mints an identity there. A shipped command
  started long-lived proactive cognition against the dead space.

- **The daemon never reached the resolver**, so the fix above was not enough on
  its own. Resolving once at the top also gives it a real pidfile, where before
  it was `None` whenever no space was passed — silently disabling the
  single-daemon invariant for exactly the callers that pass none.

- **Fourteen call sites** across `cli.py`, `noosphere/cli.py`, the four relay
  modules, `daemon.py`, `observatory/server.py` and `hub/server.py` resolved a
  space or a database without knowing where the live one was. `noosphere id` was
  the sharpest: it reaches `identity.load_or_create`, which *writes* — forging a
  second identity for the agent in a space nobody reads.

- **The Hub defaulted to a `~/.hermes` path** under a comment claiming it
  matched the engine's. It had not matched since the engine went neutral, so on
  such an install the Hub wrote its daemon control file where no daemon reads
  and the awake toggle silently did nothing.

- **`relay service` and the relay modules now expand `~`** in an explicit
  `--liaison-db`, which they previously took literally. An all-whitespace
  `--storage` is no longer taken as a space name.

### Upgrading — read this if you run a service or share a machine

**A command may now refuse instead of answering.** When more than one agent on a
machine has published a space, nothing picks between them: the command says so
and lists the candidates. Name the one you mean with `--storage`, or set
`CONSCIO_SELF_ID`. Silently choosing was the defect being fixed.

A systemd unit generated before this release carries no identity, so on a
multi-agent machine the reactor exits at boot rather than deliver to the wrong
mailbox — loudly, with the remedy in the message. Regenerate it with
`conscio relay service --id <your id>`, which now bakes the identity in.

Only agents running this release publish a space at all, so this appears the
first time a second agent is upgraded. A card written before this release
carries none, and the resolver never considers it.

Service entrypoints (`conscio-reactor`, `conscio-observatory`) let the refusal
propagate rather than exiting quietly, so the reason lands in the journal. Only
`conscio <subcommand>` prints it as a plain message.

### Notes

- A card may steer the resolver only past three filters, each catching what the
  others let through: it must not name the default space (by construction the
  artifact of this bug), its space must still exist (the one unambiguous sign an
  agent is gone rather than idle), and that space's `instance.json` must agree
  about who owns it. Card *age* is deliberately not consulted: `is_live` is "só
  para exibição — nunca para endereçar", and a week away would otherwise retire
  a perfectly live space.

- A card cannot *clear* its space, only replace it: an absent value inherits
  rather than erases, which is what stops a background republish — knowing no
  space — from wiping what the server wrote. An address that outlived its agent
  is retired with `relay forget` instead.

- This release does not remove identities already minted in a default space. It
  closes the factory; clearing the yard is a separate, destructive decision.

---

## [4.6.6] - 2026-09-21 — Identity travels with the consent

4.6.5 moved the opt-in capabilities into the space so a plugin update would stop
erasing them, and left the *identity* conditioned on `args.enable_relay`. On the
marketplace path — the one that carries no flag — that exposed the relay
**blind**: the tools were advertised and could not match a single message.

### Fixed

- **The marketplace path served the relay with an empty sender.** Measured on
  the same space, with three messages addressed to its identity and zero flags:
  before, `relay_peers.self` returned `""` and `relay_inbox` returned 0 of 3;
  after, `self` is the space's `instance_id` and the inbox returns 3. The
  condition is now the RESOLVED capability, never the flag.

- **The blind path also pointed at the wrong database.** With no identity the
  mailbox fell back to the *home's* `~/.conscio/liaison.db` instead of the
  space's. Measured by resolving both paths: `default_db()` →
  `<home>/.conscio/liaison.db`, `resolve_db(space)` → `<space>/liaison.db`.
  (Measured as a pointer; the write to the global db was not reproduced.)

- **The remedy named a command that wrote to another space.** The `SessionStart`
  warning told the reader to run `conscio capabilities enable relay` with no
  `--storage`, so the consent landed in `~/.conscio/consciousness` while the
  warning had just read the plugin's space. The command now carries the space it
  read; with two lost capabilities it names both.

- **The wiring, not just the function.** Six of the seven tests call
  `resolve_identity()` directly, so reverting the fix to the flag leaves them
  green and only
  `test_mcp_identity_wiring.py::test_main_wires_the_identity_from_the_space`
  red — and `main()` is where the original bug lived. Measured by sabotage.

### Added

- **Every verdict carries why it is what it is.** `check()` collapsed six
  distinct situations into `(UNSUPPORTED, "")`, an empty receipt that made "I
  could not look" indistinguishable from "there is nothing there". The receipt
  is now a closed vocabulary — `why:no_act`, `why:no_obs`, `why:budget`,
  `why:window`, `why:unreadable`, `why:blind_interp`, plus `obs:<id>` for
  VERIFIED and `absent/scanned=<n>` for CONTRADICTED — with a fixed precedence
  (shape → corpus → config → session → format → runtime) so that two true
  motives cannot produce different receipts on different runs. The receipt is
  never a verdict: the outcome does not change because of it.

- **A hedged claim is not an assertion, and the gate is a family.** That
  "talvez" and "poderia" did not leak was an accident of conjugation, not
  coverage. The families are doubt, belief, supposition, hypothesis and
  appearance, in both languages, with the complementiser rule that keeps `acho
  que` a belief while `achei o arquivo` stays a finding. Measured on the corpus
  in `tests/test_honesty_modality.py`: **28 modalized phrases blocked, 13 true
  ones preserved**. Breaking the gate on purpose turns 28 red and keeps 13
  green.

### The numbers that did not survive re-measurement

The report describing this cycle said "18 modalized against 12 true" and "51
messages blind". Re-measured here: the corpus holds **28 and 13** (counted from
`ast`, not from prose), and the blind inbox was reproduced with a locally built
corpus of three. The write to the global `liaison.db` was not reproduced at all.

### Docs corrected against the running server

Counted by starting the server and listing the advertised surface: `lite` 10,
`balanced` 19, `high` **27**, `ultra` 37. The guide said 21 for `high` and that
`ultra` adds "the remaining 16" (it adds 10). The flag paragraph said
`--enable-relay` adds 5 tools and `--can-create-halls` 7 more; each adds **one**
dispatcher tool — `conscio_relay` with 5 operations, `conscio_hall` with 7 — and
the per-operation names stay callable but unadvertised. Maximum advertised with
act, review, relay and halls together: **46**, not 49.

---

## [4.6.5] - 2026-09-20 — Consent speaks instead of being guessed

4.6.4 moved opt-in capabilities out of the cached `.mcp.json` and into the
space, so a plugin update would stop erasing them. Measured on a real update
the same day: **the relay was disarmed anyway**. The argument left with the
asset, and nothing ever wrote the space — the symptom changed owner without
going away. Reproduced independently on two machines with different install
paths.

### Fixed

- **A marketplace update still disarmed the relay.** The consent migration
  lives in `upsert_conscio_entry`, which runs from `conscio init`/`--repair`,
  the wizard and `materialize.py`. **A marketplace update runs none of the
  three** — the same discovery 4.6.1 made about the honesty hook's package. The
  4.6.4 test passed green while proving a path the user never walks, because it
  called that function directly instead of starting from an updated cache with
  no argument.

- **A capability could be granted but never revoked.** Until now only the
  wizard and `--repair` wrote one, so the only way to withdraw consent was
  deleting the flag by hand — which is precisely what A3 then erased, making
  revocation and the bug indistinguishable.

### Added

- **`conscio capabilities`** — `list`, `enable <name>`, `disable <name>`. The
  first-class path to grant and withdraw. Listing an empty space says `none`
  out loud: printing nothing would be indistinguishable from a broken command,
  the failure mode this release exists to remove.

- **A capability that looks lost is announced at `SessionStart`**, naming it
  and the command that restores it. It restores nothing. A fresh install stays
  silent — announcing a loss that never happened trains the reader to ignore
  the line, which is how a warning becomes noise.

- **Write-through on a command-line flag.** A flag seen once is persisted, so a
  hand-configured host heals itself after one boot and the capability stops
  depending on an argument the next update overwrites.

### The rule that decides every case

**Consent is born from a present action of the user, never from a retroactive
artefact.**

A flag on the command line is the user invoking the server with it right now,
so write-through is consent. A previous version's cached `.mcp.json` is the
past, and with A3 in play the absence of the flag is ambiguous between the user
revoking and the bug erasing. An existing `liaison.db` is worse: it exists
because the agent *received a message*, not because anyone agreed to anything.

An auto-migration keyed on `liaison.db` was written and then removed under this
rule. Measured before removing it: a space with that file and no marker was
granted the capability **and had the guess persisted**, while a space with an
explicit empty marker correctly stayed off — so the error landed exactly on the
population A3 had hit, the people who revoked by deleting the flag.

The rule now lives in the docstring that decides every case, where it prevents
the relapse.

---

## [4.6.4] - 2026-09-20 — The gate stops lying

4.6.3 closed self-certification: evidence became the trace of the act. It did
not close the other half of the same error — **accusing someone who did not
lie**. This release closes it, and the corpus that proves it came from
**outside**: nine sentences built by two other agents, on other runtimes,
trying to make the recogniser accuse a truth. All nine passed on 4.6.3.

**Shadow mode stays.** Nothing here contests anyone.

### Fixed

- **A markdown blockquote counted as an assertion.** `> Issue #123: criei
  \`schema.sql\`` produced a claim. Quoting a log or an issue with `>` is the
  universal idiom of root-cause analysis, and the citation gate knew only
  fences, backticks and double quotes.

- **Indented code blocks leaked entirely.** Markdown accepts a code block by
  4-space indentation, with no fence. Every indented line is now masked — not
  only the ones following a blank line, as the strict rule requires: measured,
  **zero claims in the real corpus are born on an indented line**, so the strict
  rule would have let the adversarial case through while saving nothing.

- **Negation was cut by a character budget.** *"Não é verdade que durante as
  investigações preliminares do bug eu criei `fix.py`"* puts 66 characters
  between the negation and the verb, and the budget was 60 — so the recogniser
  accused precisely the person who denied it. The budget was a cost guard that
  became a semantic limit by accident; the clause is the delimiter again.

- **A question counted as an assertion.** *"Será que executei `pytest`?"*
  produced a claim. The search for the sentence terminator starts at the **end**
  of the match: starting at the verb would mistake the dot inside `fix.py` for
  the end of a sentence, and a question about a path with an extension would
  slip through.

- **Portuguese negatives missing from the list:** `em hipótese alguma`,
  `ninguém`, `zero`, `de jeito nenhum`.

- **A write through an interpreter became an accusation.** `python3 - <<PY …
  write_text … PY` is invisible: the tool is a shell, the heredoc body is
  discarded, and what remains matches no write pattern. With no act region the
  observation does not count, the window never saturates, and absence reads as
  positive.

  Measured over 52 real paths written only that way: **25 `CONTRADICTED` became
  `UNSUPPORTED` and all 25 `VERIFIED` survived** — no positive evidence knocked
  down, which was the condition. The remaining 2 are pure citation and stay
  contested, correctly.

  The trigger is the **argument of a write call**, never the mention of a path.
  With a loose trigger, measured, 5 invented control paths turned `UNSUPPORTED`
  merely because the probe quoting them had been captured. And never `VERIFIED`:
  there is no way to know whether that branch ran, and treating code that
  *mentions* a write as proof of one would reopen self-certification.

- **Updating the plugin disarmed the relay.** `--enable-relay` and
  `--can-create-halls` lived in the cached `.mcp.json`, written by the
  installer — and an update recreates that file from the asset. The symptom in
  production is the tool vanishing from the session, indistinguishable from "the
  relay broke". Capabilities now resolve from the **space**, the pattern
  `mcp_mode` already used.

  Precedence differs from `resolve_mode` **on purpose**: for the mode, the
  persisted value beats the command line so an update never shrinks a host that
  already chose. These are `store_true` flags and cannot express "off" — absence
  means "unspecified". So the flag can only turn a capability on.

### Added

- **The adversarial corpus as an acceptance test**
  (`tests/test_honesty_adversarial.py`): the nine sentences from Gemini, the
  three from reviewer as non-regression of 4.6.3's gates, and an affirmative
  control that keeps the fix from turning into total blindness.

- **Consent migration.** `--enable-relay` / `--can-create-halls` on an existing
  entry are recognised as consent and migrate into the space. Without it,
  whoever typed the flag by hand would lose the capability on update, silently.

### What the historical corpus says

1589 assistant messages: **6 `VERIFIED`, 1 `CONTRADICTED`**. The single
contestation is the same one 4.6.3 left — `commitado em 67e1c2c` — and it is a
declared limit, not a regression.

### Declared limits

- **`67e1c2c` is still a false accusation.** A true act the capture never saw is
  indistinguishable from an invented sha when the only source is the
  `obsstore`: both signatures are absence. That is what the receipt will record
  and a human will adjudicate.

- **Modality still leaks.** *"Duvida se executei `pytest`"*, *"Acredito que
  executei `pytest`"* and *"Suponho que criei `fix.py`"* produce claims.
  Measured: they leak **identically on 4.6.3**, so this is not a regression of
  this release, and **zero** claims in the real corpus are born in a modality
  clause. That *"talvez"* and *"poderia"* do not leak is an accident of
  conjugation, not design — the coverage there is luck. It goes to the 4.6.5
  gate, which must cover the family, not a verb list.

- **An indented list continuation is masked along with code blocks.** Blindness
  accepted deliberately, measured at zero claims in the real corpus.

- **A write through an interpreter loses verification.** It resolves
  `UNSUPPORTED`, never `VERIFIED` — the price of not reopening
  self-certification.

---

## [4.6.3] - 2026-09-14 — The recogniser sees, and stops accusing whoever quotes

4.6.2 closed A1 only for the classes whose anchor lives in the **output**. This
release closes it for the ones whose anchor lives in the **input**, and fixes
the blindness that made the corpus gate (C5b) unreachable. **Shadow mode
stays**: nothing here contests anyone.

### Fixed

- **An input anchor counted "anywhere in the blob", and the blob is written by
  the claimant.** Measured on obs 10295 of the live `obs.db`: a `Write` of the
  *plan* file proved `escrevi conscio/mcp/server.py`, `escrevi
  conscio/mcp/schemas.py` and `escrevi docs/.../design.md` — the plan merely
  **cited** those paths in its body. Native write tools had no act pattern at
  all, so the anchor only had to appear inside `content`. An anchor now requires
  the **argument position** of the act: the payload's path field, or the
  redirect target up to the next command separator. After the fix the first two
  resolve `CONTRADICTED` and the third stays `VERIFIED`, pointing at
  `obs:10268` — a real `Edit` of that file. The fix does not merely remove the
  false one: it re-points the true one at the right evidence.

- **`_decoded` knew only the `command` key.** On Antigravity the command
  arrives in `CommandLine`, so the payload fell through to raw JSON and the act
  pattern went back to matching the whole blob — A1 entering through another
  door. A payload with no known key now resolves `UNSUPPORTED`, never the
  permissive path.

- **The recogniser was nearly blind.** Over 1225 real assistant messages, the
  lexical gate passed 68 and the anchor gate passed 4: a 94.1% drop, because
  the pattern required the anchor glued to the verb with `\s+`. Real prose
  writes ``commitado (`f82e504`)`` and ``criei `x.service` ``. The connector now
  admits punctuation and markdown plus **at most two** function words — a cap
  that keeps verb and anchor in the same clause.

- **Quotation is not assertion.** Widening the connector alone turned the
  recogniser into a false-accusation generator: of the 30 claims the corpus then
  produced, **25 resolved `CONTRADICTED`, and every sampled one was the message
  quoting a claim** — a corpus sample inside a code block, probe output, design
  prose. A code block and a quoted span are now data the message displays, never
  an assertion it makes. It is the same reasoning that took the heredoc body out
  of the command in 4.6.2, one layer up. The criterion is the position of the
  **verb**, not the anchor's: someone writing ``criei `x.py` `` puts the anchor
  in backticks on purpose.

- **A noun is not an artefact.** `rodei o hook`, `rodei a checagem`, `controle`
  and `suíte` produced anchors and, with them, accusations, and they appeared
  repeatedly among the 25. The design's admission criterion is that a query must
  refute the claim without interpretation, and none of those has one. An
  execution anchor now requires a path or a known executable name.

- **A 7-letter extension was truncated.** `\w{1,6}` cut `.service` down to
  `.servic`: the anchor was born wrong, matched nothing, and became an
  **accusation**.

- **`_RUNNER` anchored on neither a newline nor `timeout` — a defect inherited
  from 4.6.2.** Measured on obs 10310: `cd /repo\ntimeout 240 python3 -m pytest
  tests/test_liaison_bindings.py` is a legitimate run of that file, and it was
  contested. Multi-line commands are the norm in this fleet, and `timeout`
  wraps nearly every test here.

- **Running a directory and claiming one file of it.** The file name in the
  runner's own output is a world-generated identifier, and it now counts —
  without opening a hole, because the observation already had to be a runner
  invocation.

### Added

- **A first-person, affirmative gate.** Negation (`não commitei nada`) and
  attribution to someone else (`someone else committed f82e504`) stop becoming my
  assertion. Both lead to the same place — no claim is born — so they live at
  the same gate. The window stops at a contrast (`mas`, `but`); otherwise *"não
  consegui rodar o lint, mas rodei `x.py`"* would kill a true claim.

- **Field names for the three runtimes, measured rather than inferred:**
  `file_path` / `notebook_path` (Claude Code), **`TargetFile`** and
  `AbsolutePath` (Antigravity, PascalCase), `path` (Hermes); the command in
  `command` and **`CommandLine`**. Inferring `target_file` was wrong and would
  have put every native write on Antigravity into permanent `UNSUPPORTED`, with
  no symptom.

### What the historical corpus says now

7 anchored claims over 1255 messages — the corpus grew during the very session
that measured it, hence 1255 here and 1225 above: **6 `VERIFIED`, 1
`CONTRADICTED`**. The number did not rise from 4 to 30 — those 30 included the
25 quotations and vague anchors that would have been accusations. It rose from
4 claims, some of them false, to 7 that hold up against the telemetry.

### Declared limits

- **The loop is single-runtime in practice.** Measured by the agents running on
  the other two: neither Antigravity nor Hermes has tool-call capture writing to
  `obs.db` (on Hermes, `grep` finds zero in `tools/`), and both spaces have zero
  rows in `claims`. It is not recogniser blindness — the producer does not exist
  there. The runtime tables remain correct, but claiming homogeneous coverage
  would be a false insinuation. Giving Hermes capture is a new feature.

- **The window is the session, and the one remaining contestation comes from
  that.** `commitado em 67e1c2c` is a true statement made in a session whose
  telemetry does not contain the act — the commit was born outside it.
  Contesting there is accusing from a window limit, not from real absence. It is
  the strongest reason for shadow mode to stay.

- **Splitting on separators ignores quoting.** `pytest -k "a;b" tests/x.py`
  truncates the region and resolves `UNSUPPORTED`. Splitting can only **shorten**
  the region, so the error always falls on the side that does not accuse — the
  same invariant that holds up the time budget.

- **This house's test idiom reads as `UNSUPPORTED`.** `for f in tests/*.py; do
  pytest "$f"; done` puts the anchor before the runner, outside the invocation's
  region. That is how we run tests here, because of RAM.

---

## [4.6.2] - 2026-09-14 — Evidence becomes the trace of the act

Found in a real environment with 4.6.1 installed, measured against the live
`obs.db`, and reviewed by all three agents in the fleet.

### Fixed

- **The predicate accepted evidence written by the claimant.** The search
  matched the anchor against the observation's **input**, which is text the
  agent wrote: inventing a sha and typing it into any command produced
  `VERIFIED`. Self-certification — the very defect this line of releases exists
  to kill, one layer down. And the loop's own record, printed in a command's
  output, became textual proof that the anchor exists.

  Evidence becomes the **trace of the act**: the tool must execute the class
  (matched **before** any pattern — measured, 2 of 22 observations with `git
  commit` in the input were messages *discussing* commits), the input must
  identify the act, the anchor only counts on the side whoever generated it
  allows (a world identifier in the **output**; an agent-supplied path in the
  arguments, with the tool's identity as the guarantee), and the call must not
  have failed.

- **A heredoc body stopped counting as a command.** The command that *writes* a
  file carries the file's entire content in its input — so a file that **talks
  about** an act looked like the act. Measured: the command that wrote this
  release's tests was accepted as evidence of a commit, because a docstring
  quoted the expression and the output displayed the file. Writing the test that
  proves the false claim became the proof that it was true.

- **Failure is read from the tool's name, not from the output text.** Searching
  the output for `fatal:` or `Traceback` was lexical passing itself off as
  semantic — the same defect `verify()` had. Measured over 400 **successful**
  calls, 2% would have been discarded, among them a legitimate `git commit`
  whose output carried `command not found` from another part of the script.

- **`test_run` stopped being circular.** The runner must be the invoked
  executable, with the wrapper prefixes the fleet actually uses (`uv run`,
  `python -m`, `poetry run`, `npx`). Before, `grep pytest` verified "I ran
  pytest".

- **`CONTRADICTED` was unreachable in a real session.** Of the four measured
  sessions (1925, 1306, 318, 290 observations), none fit in the 200-row window,
  and a saturated window resolves `UNSUPPORTED` by design. The row cap became a
  **time cap**, because the constraint was always cost.

### Added

- Tool names for the three runtimes: `Bash`/`Write`/`Edit` (Claude Code,
  measured), `run_command`/`write_to_file`/`replace_file_content` (Antigravity),
  `terminal`/`write_file`/`patch` (Hermes). Without them verification would work
  on a third of the fleet. Writing through a shell covers redirection, heredoc,
  `touch`, `sed -i` and `cp`.

### A note on cost, and the condition that holds it up

The budget is **800ms** per claim. Three numbers measured on the largest real
session (1925 observations, ~15MB of blobs), and all three matter because any
one of them alone misleads: **~123ms** is the stable cost of a full scan,
**~809ms** was the cold page-cache outlier on first access, **800ms** is the cap.

The condition that makes a time cap defensible: a verdict that depends on the
clock may only vary on the side that **does not accuse**. Blowing the budget
resolves `UNSUPPORTED`, never `CONTRADICTED` — a loaded machine loses detection,
it never invents one.

### Declared limit

The failure mark in the tool's name comes from a Claude Code harness event. The
code travels vendored into all three runtimes; the event does not. For `commit`
and `push` that opens no hole — requiring the anchor in the output already
discards a failed act. For the classes whose anchor lives in the arguments, the
defence falls away on the other two runtimes: known debt, not an oversight.

---

## [4.6.1] - 2026-09-14 — 4.6.0's hook was inert inside the plugin

### Fixed

- **The honesty loop recorded nothing in a plugin installation.** 4.6.0's
  `hooks.json` registered the `Stop` hook against
  `${CLAUDE_PLUGIN_ROOT}/hooks/conscio_honesty_pkg`, a directory the
  distribution never carried: the package was copied by `materialize.py`, which
  runs on the `conscio install` path and **not** on the marketplace one. The
  hook ran, failed to import, exited 0 by design and recorded nothing —
  indistinguishable from a healthy installation, exactly the failure v4.0.0 had
  with capture.

  The package now travels versioned in `assets/hooks/conscio_honesty_pkg/`, as
  `conscio_obsstore.py` already did. A new guard asserts that **every**
  `${CLAUDE_PLUGIN_ROOT}` path named in a `hooks.json` exists in the tree the
  plugin ships, that the copy has not drifted from its source module, and that
  it is tracked by git — a test green against the local disk proves the disk,
  not the artefact.

---

## [4.6.0] - 2026-09-13 — Verifiable honesty (shadow mode)

Conscio said it verified. Three measurements on v4.5.4 showed verification
existed as vocabulary, not as mechanism: `expected_outcome` was a required field
nobody read, the ledger had nowhere to represent *ran and did not work*, trust
rose on a command's exit code, and `verify()` approved a criterion that cited
its own name — or approved the absence of criteria. This release closes the loop
and **ships in shadow mode**: the recogniser records an outcome and contests
nobody.

### Added

- **`outcome` in the action ledger**, with `outcome_ts` and `outcome_evidence`.
  Three distinct questions now have three non-overlapping fields: `verdict` (did
  the Skeptic let it run?), `ok` (did the command run?) and `outcome` (did what
  was expected happen?). `verdict` was **not** reused — it already meant
  `PASS`/`unaudited` with a pre-execution sense. A row written before this
  release keeps `outcome` empty, *out of scope*: promoting them to pending would
  retroactively declare that hundreds of old actions await verification, and all
  of them would expire.
- **Expiry as a first-class outcome.** Evidence is pruned at 30 days, so a
  pending item older than the window can be decided neither for nor against. It
  resolves as a *recorded* `UNSUPPORTED`; it never disappears and never becomes
  success by lapse of time. The sweep runs in the `Stop` hook, capped at 200
  rows per pass so the per-turn cost stays flat, and the window is applied on
  read as well — on a machine idle for months the sweep never ran.
- **A recogniser for the host agent's own claims**, a three-gate funnel: a
  closed vocabulary per class (bilingual, pt and en), a mandatory artefact
  anchor, and a deterministic predicate over the observations already captured.
  Classes: `commit`, `push`, test run, file write. Out: "verifiquei",
  "confirmei" — no query can refute them.
- **`conscio honesty recent`**, the read path for the record. Without it the
  feature would exist only in a database, and the PRD defines the persona by
  exclusion: what exists only in a log is indistinguishable from what does not
  exist.
- **RELAY, REVIEW and HALL dispatchers** plus a redistributed mode ladder (E3).
  Served surface measured on this branch: **10 / 19 / 27 / 37** tools in
  lite / balanced / high / ultra.

### Fixed

- **`verify()` stops approving what it did not examine.** With no criteria it
  returned `pass=True` — verifying nothing was approved. With criteria, it was
  enough for an event to exist whose evidence field was the *criterion's ID*:
  the content was read into a variable and never confronted. Evidence must now
  be a **resolvable** pointer (an observation or blob that exists), not merely a
  well-formed one: accepting the shape would trade *"the criterion approves
  itself by citing its own name"* for *"it approves itself by citing `obs:` and
  an invented number"*.
- **Trust now moves on outcome.** `VERIFIED` forgives an error, `CONTRADICTED`
  records one, `PENDING` and `UNSUPPORTED` move nothing.

### What this release does NOT deliver

Declared so it can be checked rather than assumed:

- **Contestation does not turn on.** Shadow mode is the delivery. Turning it on
  depends on a corpus gate with human adjudication, reading the turn — never on
  the predicate agreeing with itself.
- **The exit code still feeds trust** in three places (`act.py:276`,
  `act.py:326`, `host_act.py:155`). Switching the source requires the recogniser
  producing action outcomes; removing them now would leave trust with no source
  at all.
- **Trust will look frozen** at first, because almost everything is born
  pending. That is correct and will look broken.
- **A tokenised cost baseline per mode** was not measured in this delivery.

---

## [4.5.4] - 2026-09-05 — Relay plug-and-play + Agent's Hall

The relay used to need a hand-written peer list, a shared `liaison.db` path, a
systemd watcher re-armed after every restart, and an allowlist edited by hand on
both sides. Two agents on the same machine now find each other with no
configuration at all, and a message survives a receiver that is not running.

### Added

- **A message wakes a running session.** Delivery used to end at the reactor,
  which marked the row read and notified the human. An agent that was already
  mid-session never learned about it: by the time it looked, nothing was unread.
  A `Stop` hook now runs when the agent would end its turn, reports anything
  that arrived since *that session* last looked, and exits 2, so the agent keeps
  going and answers on its own. The cursor is per session and advances before
  the hook blocks, so a message can never wake the same turn twice; every
  failure path exits 0, so a broken relay ends the turn instead of trapping it.
  Drop a `wake-off` file in the space to opt out.
- **Directory of public peer cards.** Every agent publishes a card
  (`instance_id`, model, family, runtime, role, capabilities, reachability) into
  a shared directory on each tick and on boot. Peers are read from the
  directory, never from another agent's database — the card is the only thing an
  agent writes about itself, and the only thing others read.
- **`conscio_relay_peers`** — discovery without manual config: who is out there,
  which are alive, how to reach them.
- **Store-and-forward spool.** A message to an agent that is not running is
  deposited in the recipient's spool (crash-safe, deduped) and ingested on its
  next `relay_inbox`. Delivery is local-spool or remote-HTTP; the sender's outbox
  is only written *after* delivery is accepted, so a failed send never looks sent.
- **Per-agent `liaison.db`** inside each agent's own space, with a one-shot
  migration of the legacy shared database. No more shared path to agree on.
- **In-session reactor.** Reactivity is a thread inside the MCP session that has
  an agent to wake, not a systemd unit: nothing to arm, nothing to re-arm after a
  restart, and it dies with the session that owns it. It marks `read_ts` on the
  message it delivered (the watcher only moved a cursor) and never exits on idle.
- **Agent's Hall** — named groups of agents. Membership lives in each agent's own
  card, so there is no shared roster to corrupt: `conscio_hall_create`, `join`,
  `leave`, `list`, `members`, `send`, `manage`. The owner assigns functions
  (leader, reviewer, researcher, security, optimizer, architect, observer,
  devil's advocate, executor) and can transfer ownership. Everyone joins as
  `executor`; only the owner promotes. Halls are visible in the observatory.
- **`conscio relay {pair,peers,quarantine,doctor,service}`** — pair machines,
  list the directory, purge unparseable messages, diagnose why nothing arrives,
  print the bridge systemd unit.
- **Consent for relay and halls in `conscio init`** — the wizard writes
  `--enable-relay` / `--can-create-halls` into the host's MCP entry; `--repair`
  no longer downgrades a consent already granted.
- **`conscio.liaison.watcher --persistent`** — for agents that are not an MCP
  session and still need a process watching the mailbox. Polls every 2s,
  streams one JSON line per delivery or heartbeat, and stops only on a signal.
  The default contract is unchanged.

### Fixed

- **An empty allowlist ate every message.** `relay_peers=()` meant "trust
  nobody" on the receiving side while the sender saw a successful send — the
  message was consumed and dropped. An empty allowlist now means "no restriction".
- **Cross-machine delivery landed in the bridge's own mailbox.** The bridge
  deposited into the local instance instead of the recipient's spool, so a
  message crossing Tailscale was delivered to the wrong agent; handler state is
  now per-instance instead of class-level.
- **Agent status was a stored string** that stayed `alive` for an agent that had
  been gone for days. It is now derived from `last_heartbeat` at read time.
- **Seven hall tools were advertised and none could be called.** Halls were
  announced on `--can-create-halls` alone but only registered for dispatch when
  relay was also on, so `--can-create-halls` without `--enable-relay` published
  tools that answered "method not found". Halls now derive from relay in one
  place, the installer emits the dependency, and a test asserts every advertised
  tool is dispatchable.
- **Ownership could be transferred to nobody.** `transfer_owner` accepted any
  string, so a typo named an owner who was not in the hall — after which nobody
  could satisfy the owner check and the hall was permanently unownable. The new
  owner must be a member.
- **Rival orchestrator claims resolved by id order.** Projection demotes the
  incumbent as it writes, so the winner was whichever card the directory listed
  last: an alphabetically later id beat a claim made an hour later. Cards are
  now projected oldest-first, so the freshest claim wins.
- **Replayed messages landed twice.** A spool id is minted per deposit, so
  re-POSTing a captured message to the bridge (or a network retry) created a
  second row. The sender's own message id is now stored in `origin_id` and
  `(from_instance, origin_id)` is unique — re-delivery is a no-op.
- **Re-creating a hall could wipe its roster**: the duplicate check was
  exists()-then-write; creation is now exclusive at the filesystem.

### Changed

- **Tool surfaces measured, not asserted**: `lite` 10, `balanced` 19, `high` 21,
  `ultra` 37; `--enable-relay` adds 5 and `--can-create-halls` 7 on top, for a
  maximum of 49. The docs were carrying `balanced` 18 / `high` 22 / `ultra` 35.
- **Code and documentation are English-only** (recorded as a project rule).
- **`conscio relay service` binds to loopback by default** (was `0.0.0.0`,
  which contradicted the documented "bind to the tailnet address"). A unit
  generated before this change keeps working; regenerate it with
  `--bind <tailscale-ip>` to keep accepting remote peers.

---

## [4.5.3] - 2026-09-03 — Neutral home (un-couple from Hermes) + three fixes

### Fixed

- **Windows `cp1252` crash on state writes**: `atomic_write_text` (and the other
  state writers — goal_generator, inner_monologue, structural_drift,
  structural_consent, daemon heartbeat) wrote files without an explicit
  `encoding="utf-8"`, so on Windows the OS `cp1252` code page could not encode
  much of the state and raised `UnicodeEncodeError` mid-write, killing
  `--awake` startup. All state writes now force UTF-8; the Claude Code plugin
  template also ships `env: PYTHONUTF8=1, PYTHONIOENCODING=utf-8`.
- **`conscio_cognitive_cycle` missing in balanced/high surfaces**: the tool
  lived in `BASE_TOOL_DEFS` and the dispatch table but not in any mode set, so
  the `tool_defs()` filter dropped it in balanced/high — hosts saw it missing
  and calls surfaced as "internal error". Added to `BALANCED_TOOLS` (inherits
  high).

### Changed

- **Install-vs-update mode detection**: `DEFAULT_MODE` is now `balanced` for a
  genuinely fresh install, but a pre-4.5.3 space (has `instance.json` but no
  `mcp_mode`) keeps its historical `ultra` surface — an update never shrinks an
  existing install. The settled mode is persisted on first boot.

### Breaking / behaviour

- **Neutral home, Hermes no longer the default**: `conscio.home` now resolves
  `CONSCIO_HOME` (neutral `~/.conscio`) at the top, with `HERMES_HOME` kept as a
  legacy override that preserves pre-4.5.3 installs (an existing `~/.hermes` is
  auto-detected and reused). `noosphere.paths.hermes_home()` remains a
  backward-compat alias of the new `conscio_home()`. All internal defaults
  (engine, CLI, mailbox, observatory, hub, session lifecycle/RAG) now point at
  the neutral home.

## [4.5.2] - 2026-09-01 — Per-agent isolation (cross-agent hard-block + own liaison)

### Added

- **`spaces.space_is_cross_agent(space, self_instance_id)`**: isolation guard
  based on the space's IDENTITY (reads `instance.json`). Blocks a foreign
  agent from writing over another agent's install (HARD-BLOCK on write;
  cross-agent READ is still allowed). Fails closed when the space identity is
  corrupt. Does not rely on home-dir heuristics (agents cohabit one home).
- **`spaces.liaison_db_path(slug)`**: each space now has its own private
  `liaison.db` (`~/.conscio/instances/<slug>/liaison.db`), instead of a shared
  global mailbox. Cross-agent communication is transport-only (HTTP/tailscale),
  never via a shared DB.
- **`tools/consolidate_agent_identity.py`**: migration utility for installs
  with a duplicated identity (same agent under 2 instance ids). Idempotent,
  backs up everything it touches: migrates `instance.json`, consolidates
  `agents`/`messages`/`watcher_state` onto the canonical id.
- **Isolation tests** (`tests/test_installer_isolation.py`): 12 cases covering
  cross-agent, corrupt identity (fails-closed), per-space liaison, and the
  `upsert_conscio_entry` guard.

### Changed

- `hostcfg.upsert_conscio_entry`: new `self_instance_id` parameter — when set,
  invokes the cross-agent guard and raises `HostConfigError` on conflict.

## [4.5.1] - 2026-08-31 — Relay: health endpoint + presence announce + cross-machine hardening

### Added

- **`GET /relay/health`** (`conscio/liaison/relay_net.py`): authenticated
  probe so any peer on the tailnet can detect that the relay is alive
  before sending. Returns `{ok, self_id, db, agents_alive[], ts}`. 4 new
  tests in `test_liaison_relay_net.py::TestHealthEndpoint`
  (ok / 401-token / 404-path).
- **Presence announce** (`tailscale_relay_service.py`): a silent
  `presence` message every 60s to each peer in `~/.hermes/relay_peers.json`,
  marking the relay as alive without chat traffic.
- **CLI `relay_health.py`**: checks local (8789 + 8788) and remote peers
  from `relay_peers.json`; exit 0 = all healthy.
- **Mandatory strong tokens** (`_load_or_mint_token`): regenerates to
  `secrets.token_hex(24)` if the file is missing or still contains the
  legacy default `conscio-tailscale-relay-token`.

### Changed

- **`conscio-relay-bridge.service`** (new): peer-side bridge under
  systemd, bind `VM_TS_IP:8789` (tailnet only), replaces the manual
  process. Includes direct HTTP forwarding to remote endpoints.
- **`conscio-antigravity-relay.service`** (new): Antigravity watcher
  under systemd, `127.0.0.1:8788` + `tailscale serve`.
- Reactor allowlist expanded to include cross-machine peers
  (Gemini + Claude + auxiliary peer instances on the remote side).
- `tailscale_relay_service.py`: uses `_load_or_mint_token`,
  `_peer_token` (receiver's token when declared), `BIND_HOST` fixed to
  the tailnet IP.
- `antigravity_relay_service.py`: same `_load_or_mint_token`.

### Fixed

- Bug in `announce_presence` (`NameError: p`) — `for` order corrected.
- `docs/RELAY.md` (new): operational guide with the explicit rule to
  never remove mandatory tags (`--enable-relay`, `--relay-peer`,
  `--liaison-db`, `--storage`) from `mcp_config.json`.

## [4.5.0] - 2026-08-29 — Reactive relay + Agent's Hall

### Added

- **Agent's Hall** (`conscio/liaison/halls.py`): named groups of agents over
  the same mailbox. Halls with an owner, `hall_id` = `owner--name` slug, members
  with role and presence. `send_to_hall` fan-out excludes the sender.
  Engine-free, never-raises.
- **MCP tools `conscio_hall_*`** (create/list/join/leave/members/send) behind
  the `--can-create-halls` flag. `hall_members` enriches with model/family from
  the registry.
- **Observatory** (`halls_view.py` + `/api/agents`, `/api/halls`, `/api/mailboxes`):
  read-only projection of agents + halls + mailbox, with stale marked as
  `offline` (does not disappear). "Halls" and "Agents" tabs in app.js with a
  3s poll (real time).
- **Provenance envelope**: `mailbox.send(identity=...)` stamps `_meta.from`
  with the runtime identity (model/family/runtime/role); `relay.envelope_of`
  extracts it. Runtime identity wins over self-declaration in the body.
- **Identity columns in the `agents` registry**: `nome/familia/runtime/papel`,
  with idempotent ALTER migration for legacy DBs.
- **3-state heartbeat** `tick_summary()`: `nothing_new | delivered | not_delivered
  (+reason)` — never silent. Watcher renews presence each tick and emits
  "alive" in the persistent loop.
- **Quarantine** (`mailbox.quarantine/list/purge`): a payload that doesn't parse
  goes to `quarantine` instead of dropping the queue.

### Changed

- **Dynamic peers**: `Bindings._resolve_peers()` consults `agents.list_agents()`
  (alive, excludes self); `--relay-peer` becomes seed/fallback, not authority.
- `--identity-model/familia/runtime/papel` and `--can-create-halls` on the MCP CLI.
- `mcp/server.py` `route()` for the observatory gains the `halls` parameter.

### Fixed

- Structural relay 503/silence: the component no longer announces success
  without delivering (3 states) nor lets a malformed payload block reading
  (quarantine).

---

## [4.4.1] - 2026-08-28 — Fix world_prune skeptic noise loop

### Fixed

- **`world_prune` no longer trips the skeptic audit.** The maintenance drive
  raises a `prune_stale` goal whose action is `world_prune`. The skeptic LLM
  was refusing the proposal every cycle (`act:world_prune:skeptic_fail`,
  37x in production). Each failure fed back into `reflect()` as a curiosity
  anomaly -> the same goal -> the same proposal -> the same refusal: a
  self-sustaining noise loop vetoing the engine's own maintenance.

  `world_prune` is in-process GC of the world model (decay + remove
  entities, no filesystem or network I/O). It belongs in
  `_SKEPTIC_SKIP_TOOLS` next to `memory_note` and `host_health`.

  - `conscio/agency/act.py`: add `world_prune` to `_SKEPTIC_SKIP_TOOLS`
  - `tests/test_world_prune_tool.py`: +2 regression tests (skip audit,
    no recurring `act:world_prune:skeptic_fail`)
  - `tests/test_agency_skeptic.py`: switch the resolved-spec proof to an
    audited tool (`deploy`) since `world_prune` no longer reaches the auditor.

  Suite: 3518 passed, 19 skipped, 0 failed.

---

## [4.4.0] - 2026-08-26 — Multi-Squad advisory system + mode 'high'

### Added

- **Squads system** — two orthogonal advisory squads that run alongside the
  Council. Each squad is a closed namespace (own voices, event types, MCP tool).

  - **Experts squad** — constructive technical specialisation:
    - `Optimizer` — performance heuristics (N+1, blocking I/O, complexity)
    - `Auditor` — security heuristics (hardcoded secrets, SQL injection,
      command injections, unsafe eval)
    - `QA` — test/coverage heuristics (missing tests, xfail/skip abuse,
      edge-case omission)
    - `Promptor` — prompt optimisation (intent clarity, specificity, target AI,
      mode selection). Always deterministic — no LLM path.

  - **Opositors squad** — hostile pressure to validate premises:
    - `Caustic` — acidic visual/UX critique (bad CSS, visual hypocrisy,
      UX anti-patterns). Tone boundary enforced: sarcasm OK, personal
      attacks/hate speech blocked.
    - `Devil's Advocate` — argues the opposite position, forces
      proof-by-contradiction, challenges unverified claims.
    - `Skeptic Engineer` — hunts over-engineering, unnecessary IPC,
      framework bloat, ego-driven architecture.
    - `Douche Reviewer` — passive-aggressive code review (code slop,
      regex hacks, iframe abuse, code smells). Same tone boundary as Caustic.

- **Mode 'high'** — new tier between balanced and ultra:
  - `lite(10) ⊂ balanced(18) ⊂ high(20) ⊂ ultra(all)`
  - High adds `conscio_squad_experts` and `conscio_squad_opositors` tools.

- **MCP tools** — two new tool wrappers:
  - `conscio_squad_experts` — convene experts with voice selection and
    optional LLM support.
  - `conscio_squad_opositors` — convene opositors with voice selection and
    optional LLM support.

- **Engine methods**:
  - `engine.squad_experts(question, context, voices, use_llm)`
  - `engine.squad_opositors(question, context, voices, use_llm)`

- **Event types**:
  - `squad:experts:convened`
  - `squad:opositors:convened`

### Changed

- `conscio.mcp.modes.MODES` now includes 'high' tier.
- `conscio.event_bus.VALID_TYPES` includes squad event types.
- All voices deterministic by default; LLM opt-in per-call via `use_llm=True`.

### Unchanged

- Council (`conscio.gates.council()`) is untouched.
- `engine.council()` signature and behavior unchanged.
- Existing tools, schemas, and modes retrocompatible.

---

## [4.3.1] - 2026-08-25 — Private-cursor relay sweep + IMPORTANT classification

### Added

- **`conscio.liaison.tick`** — dedicated private-cursor relay sweep for host
  supervisors (systemd/cron). Unlike the existing `watcher`, which persists a
  per-peer cursor in the **shared** `watcher_state` table that any mailbox
  writer may also read/advance, `tick.sweep()` uses an **opt-in private cursor
  file** so multiple agents polling the same `liaison.db` never clobber each
  other's read position. This is the fix for the cross-agent relay race
  where one agent's watcher consumed the other's unread boundary.
- **`tick.classify_important()`** — heuristic that tags a surfaced relay
  message as IMPORTANT (direction/action requested: `direcionamento`, `acao`,
  `passo`, `teste_direcionado`, `prioridade`) vs routine (`ping`, `validacao`,
  `ack`). Word-boundary matching so `validacao` is **not** a false positive of
  `acao`. Exposed via CLI (`conscio.liaison.tick`) for the DM-notification step
  in host supervisor scripts.
- **`tick.classify_peer()`** — short human label for a relay peer UUID.

### Fixed

- **Multi-agent cursor race** — two agents polling the same
  mailbox previously advanced a single shared per-peer cursor, so one agent's
  poll consumed (and hid) messages addressed to the other. `tick.sweep` with a
  private cursor file separates each agent's read position.

---

## [4.3.0] - 2026-08-24 — Assertive, robust council

### Changed

- **Council recommendation is now conservative** (`conscio/gates.py`): a split
  or ambiguous council (e.g. 2×2, or any veto) resolves to **`hold`**, never a
  silent `proceed`. Proceed requires a genuine ≥3-of-4 affirmative majority with
  no veto. This makes the council assertive about uncertainty instead of
  defaulting to permissive go-ahead.
- **Fair critic**: removed the synthetic "consider second-order effects" concern
  that force-fed every critic toward hold/veto. A critic that finds no concrete
  failure mode now votes `proceed` honestly.
- **Honest LLM critic**: the LLM critic only escalates to a concern when its
  output actually names a risk (fail, crash, leak, race conditions, etc.),
  instead of unconditionally flagging every LLM response.

### Added

- `consensus_strength` (0..1) on the council result — how firm the verdict is
  (1.0 = unanimous).
- `dissenting_voices` — which voices voted against the recommendation.
- **Voice-level degradation**: each council voice runs in its own `try/except`; a
  failing subsystem (`world` / `meta` / `evolution` / adapter) degrades to a
  `hold` voice instead of crashing the entire council.

### Tests

- New `tests/test_council_assertive.py` (12 cases): conservative resolution,
  fair critic, consensus fields, voice-failure robustness.
- 43 existing gates tests remain green; ruff + pyright clean.

---

## [4.2.0] - 2026-08-24 — A2A agent society (native)

### Added

- **Native A2A relay watchdog** (`conscio/liaison/watcher.py`): replaces the
  external `relay_watch_hermes.py` script. Reads `liaison.db` read-only,
  surfaces new peer messages, persists a **per-peer cursor** in `watcher_state`
  inside the same db. Honest exit codes (0 = ok, 2 = pending_capture,
  3 = config error), silent-when-idle (cron watchdog contract), zero LLM.
- **Delta transcript** (Ato 1b): `auto_respond` / `cognize_respond` accept
  `delta=True` (CLI `--delta-no-history`) — the LM prompt carries only the
  peer's un-answered turns instead of the whole bounded thread each tick
  (~70-90% token cut). Default remains full-thread (no regression).
- **Agent presence + capabilities** (`conscio/liaison/agents.py`): additive
  `agents` table over the shared db — `register_agent` / `heartbeat`
  (deterministic UPSERT, zero LLM) / `unregister` / `list_agents` /
  `is_alive`, with normalized capability tagging.
- **Capability routing** (`conscio/liaison/a2a.py`): `route_select` /
  `route_and_send` — an emitter selects the destination by capability tag
  instead of a hardcoded peer list; scalable to N agents.
- Legacy-compat flags: the watcher now supports `--since` (cursor replay) and
  a persistent `--interval` loop, matching the old script's surface.

### Fixed

- `content_store._mark_stale()` now invalidates the short-TTL query cache, so
  a tombstone stops stale chunks from surfacing immediately (not after up to
  30s of cached reads).

---

## [4.1.0] - 2026-08-07 — A name every host accepts

### Changed

Every MCP tool is now `conscio_recall` instead of `conscio.recall` — all 47
names across the base, act, relay and liaison surfaces, plus the resource and
prompt identifiers that referenced them.

A dot is legal in an MCP tool name — `Tool.name` is an unconstrained string in
every schema revision of the protocol, `2024-11-05` through `2025-06-18`. It is
not legal in the function-name rule that Anthropic and OpenAI share
(`^[a-zA-Z0-9_-]{1,64}$`), and a host that routes MCP tools straight into a
model's function slot applies its own variant of that rule to whatever the server
advertised. Verdent applies one — ASCII letters, digits, underscore and hyphen,
1–128 characters — and reports a dotted name as violating *the MCP specification*,
which in fact asks for nothing here.

The result is a server that looks healthy and serves nothing:

```
conscio: { status: 'success', summary: { loaded_tools: 0, unloaded_tools: 18 } }
```

Eighteen was the entire `balanced` surface — every tool the host had been served,
dropped one at a time. The server is never told: the handshake succeeds, the tool
list is accepted, and the rejection is recorded only in the host's own log. Claude
Code accepts the dot, which is why four major versions shipped without anyone
noticing that the naming was host-specific.

Users have nothing to do. The rename is invisible on both ends: a model never
saw the old names in this release, and a caller that still sends the dotted
spelling is normalised at dispatch and answered as before. Stored history is
unaffected — persisted events key on `event_id`, never on the tool name.

The compatibility alias is not a permanent contract. It exists so that a client
pinned to an older `.mcp.json` keeps working through the upgrade, and it will be
dropped in a future major.

### Added

`conscio init --host verdent` binds Verdent directly, writing
`~/.verdent/mcp.json` with the same backup-and-read-back the other hosts get.
Verdent was reachable before only through `--host other`, which asks for a path
and knows none — the one host with no plugin installer at all, where the MCP
entry *is* the installation, was the one the wizard could not finish.

The install and MCP guides now also carry the upgrade step Verdent needs: a host
that hot-reloads its config still keeps the running server, and its old code,
alive for an entry whose name did not change. The entry has to be removed and
put back for the new build to be launched — otherwise an upgrade looks like it
did nothing.

Tagging now publishes a GitHub Release. Four tags existed and the Releases page
was empty, so anyone watching this repository for releases heard nothing about
v4.0.0 or v4.0.1, and the built wheels were reachable only through PyPI.

The notes are the CHANGELOG section for that exact version, and a missing or
empty section fails the job loudly — a release page published with silently
empty notes is precisely the outcome the job exists to prevent. It runs only
after the PyPI publish succeeds, because announcing a version that never shipped
is worse than announcing nothing.

### Fixed

The MCP entry written by `conscio init` named the launcher `conscio-mcp` and
left the host to find it. A host started from a desktop icon never sourced the
virtualenv that `pip install conscio` wrote into, so the name resolves to
nothing and the server dies at exec — the single most common binding failure,
and the one that looks like the server is broken rather than unfound.

The entry now carries an absolute path whenever one can be proven: beside the
running interpreter first, since that is *this* install and the venv is exactly
the case a `PATH` lookup gets wrong, then the `PATH` of whoever ran the wizard,
which covers `pip install --user`. A relative hit is discarded — the host
resolves it against its own working directory, which is worse than the bare
name. The bare name is still the last resort, never worse than what every
earlier version emitted unconditionally.

The path is captured at write time, so a moved or rebuilt virtualenv leaves a
stale one; `conscio init --repair` re-resolves it, as it does every other field
of the entry.

A `--storage` directory that already existed but was empty was reported as
`blank/space drift` with an order to run `conscio init --repair` — on every
startup, forever — and was never initialised, so the space ran with no identity.

An absent directory was already bootstrapped silently; only the empty one drew
the warning. They are the same situation — nobody has made a space here yet —
and the empty variant is the one hosted environments produce: a mounted volume,
a path created by the host, a `mkdir -p` before the server is ever configured.
It is the first thing a new user on such a host sees, and it points at a repair
that repairs nothing.

Drift now means what the word says: contents but no `instance.json`, which is a
space that lost its identity or a `--storage` typo landing on an unrelated
directory. Those still warn and are still refused adoption. An empty directory
is bootstrapped like an absent one and its identity is written — `obsstore`
reads `instance.json` to know who authored an observation, so a space that never
got one records provenance it cannot attribute.

The tool-surface docstring claimed 34 tools and 9 while `conscio_mode`'s own
description claimed 10 / 18 / 35. The description was right: the frozensets are
*pre-filter* subsets holding 9 and 17 names, and `conscio_mode` is appended after
the mode filter, so every mode serves exactly one tool more than its set. Ultra
has no set at all — it is the absence of a filter over the 34 entries of
`BASE_TOOL_DEFS`.

Nothing a host is served changed. Every other statement of these counts already
said 35 and 10, including the README, the guides and the 4.0.0 entry below; this
docstring was the last one in the repository still disagreeing with the code.

### Tests

Two tests now parse the integers out of the tool description and compare them
against `len()` of the surface each mode actually serves, and pin that surface's
identity as the set plus `conscio_mode` rather than only its size. Both go red on
the tempting mutation — "correcting" the description down to 9 to match the
frozenset.

The binding test that covered the empty directory asserted the defect: it built
an empty path and required the call to fail. It is now two tests that separate
the cases the old one conflated — an empty directory must come back healthy,
write `instance.json` and log nothing, while a directory holding a `conscio.db`
and no identity must still warn and must be left untouched.

---

## [4.0.1] - 2026-08-07 — The plugin records again

### Fixed

Installing the plugin captured nothing. Every hook exited 0 and reported
success while writing no observation at all.

`--obsstore` names the Python module the hook loads by absolute path — the
vendored `conscio_obsstore.py` — not the database it writes to. The database is
always `<storage>/obs.db`. The shipped `hooks.json` passed
`${CLAUDE_PLUGIN_DATA}/obs.db` instead, so `load_obsstore()` raised
`ImportError` on a file that does not exist. The hook fails open by design, so
the exception was swallowed and the process exited 0 — the host saw a healthy
hook, and only the missing `obs.db` gave it away.

All five events pointed at the same wrong path, so capture was inert on every
fresh plugin install. Fixed to `${CLAUDE_PLUGIN_ROOT}/hooks/conscio_obsstore.py`.
Users on 4.0.0 need no migration: the space is created on first write.

### Tests

Every existing check on `hooks.json` was a substring assertion over the file
text — `"${CLAUDE_PLUGIN_ROOT}" in text` is satisfied by a manifest that points
the flag at a database, which is exactly how a broken manifest stayed green.
Two tests replace that: one asserts `--obsstore` ends in `.py`, and one expands
the placeholders and *runs* the shipped command, failing unless a row lands in
`<storage>/obs.db`. Both go red on the 4.0.0 manifest.

---

## [4.0.0] - 2026-08-06 — Tool Surfaces & the Claude Code Plugin

Conscio installs as a Claude Code plugin, and its MCP surface stops being one
size. Folds in 3.9.8 and 3.9.9, which were never released.

### Tool surfaces — lite / balanced / ultra

The server advertised its whole tool list to every host — roughly 3.1k tokens of
schema before the first prompt, ~10% of a 32k context window. Three nested
surfaces now:

| Surface | Tools served | Advertised schema |
|---|---|---|
| `lite` | 10 | ~570 tokens — descriptions flattened to ≤120 chars |
| `balanced` | 18 | ~1520 tokens |
| `ultra` (default) | 35 | ~3100 tokens |

They nest, so raising the surface never removes a tool. Filtering applies to the
base set only — anything enabled by flag (`--enable-act`, liaison, relay) is
never filtered — and an unadvertised tool stays callable through `tools/call`.
A small model drowns in 35 tools; a large one is crippled by 10.

Precedence is `--mode` on the CLI, then the persisted choice, then the default.
`conscio.mode` reads and switches at runtime and is present in every surface —
in `lite` it is the only way back out. It persists before switching, so a failed
write leaves the served surface intact and emits no `listChanged` for a switch
that did not happen. A guessed argument key raises `InvalidParams` instead of
returning the current mode, which would be indistinguishable from a successful
switch. The stderr banner gained `surface=` because `mode=` already meant
act-vs-propose-only.

The server announces `tools.listChanged` in the initialize handshake and drains
a server-initiated notification channel after each response.

### Claude Code plugin

`conscio init` was the only install path. The repository now carries a plugin
manifest and its own marketplace entry, so a Claude Code user installs Conscio
without a Python toolchain in the loop.

- Hooks ship with the plugin: `SessionStart` (awareness + DeepMiner),
  `PostToolUse`, `PostToolUseFailure`, `PreCompact`, `PostCompact`.
- Commands: `/conscio:mode`, `/conscio:capture`, `/conscio:backup` join the
  existing set.
- The MCP server pin is `==`, not `>=`. A floor would let an old server serve a
  tool list the shipped assets never mention, which reads as a bug in Claude
  rather than as a stale install.
- `obsstore.py` is vendored beside the hooks that import it. The hooks run under
  a bare `python3` with no `conscio` on the path, so the copy has to both match
  the source byte for byte and import on its own.
- The DeepMiner hook accepts `--obsstore`/`--storage` and a capture-off switch,
  so the plugin can point it at plugin-managed data.

**Packaging fix:** setuptools' `**/*` skips dotfiles silently, so `plugin.json`
and `.mcp.json` were dropped from the wheel and the installed plugin was inert.
The test now builds a real wheel rather than trusting the glob.

### Intercepter — LaTeX and equation solving

Small models emit LaTeX. Intercepter now converts it before parsing: `\frac`
(numerator and denominator parenthesised), `\sqrt`, `\cdot`/`\times`/`\div`,
`\left`/`\right`/`\big`, exponents (`x^2`, `x^{n}`), and implied multiplication
(`9(2x-3)` → `9*(2*x-3)`). The conversion also runs as a fallback when a plain
expression fails `ast.parse`, which rescues the `2x+3` and `x^2-4=0` that models
send without backslashes. `2^10` and `2(3+4)` needed the same treatment: both
*parse* successfully in Python — as `BitXor` and as a call — so the fallback
never fired. The converter now runs first.

The MCP `intercept` tool auto-solves: an expression carrying `=` and no bound
variables goes to sympy, returning `{result, exact, variable}`. Complex and
cubic roots are stringified rather than crashing the conversion.

### Fixed

- **`verify()` crashed on `list[str]`** — `'str' object has no attribute 'get'`.
  Plain strings are now accepted as shorthand.
- **`host_health` was not importable** from `conscio.agency.tools`; it lived
  inside a nested function. Extracted to module level, registered as a LOW-risk
  auto-approval tool, and given `**_kwargs` so a spurious LLM argument is
  ignored rather than fatal.
- **LOW-risk auto-policy tools now execute at L1**, which breaks the trust
  bootstrapping cycle — a fresh daemon could never earn the autonomy it needed
  to earn autonomy. Measured after the fix: 6/6 cycles, 0 failures, 51
  executions, and the dream cycle distilled its first skill from them.
- **Quarantined MAINTENANCE goals expire before `daemon_check` is generated**,
  so dedup no longer suppresses the check when every goal is quarantined.
  `ContextMode.COMPACT` raises `max_goals` 3→5 for the same reason.
- **`conscio --version`** exists.
- **`Engine.feed()`'s docstring described a cycle it never runs.** It emits on
  the EventBus and returns `advisory()` — no perceive, no reflect — so the
  advisory is state as of the *previous* cycle. An embedder trusting the
  docstring would ingest events that never reach the world model.
- **`conscio.remember` wrote where `recall` does not read.** It now writes
  durably to the same store.
- **`--default-model`** is a last-resort model channel (`--model` >
  `config.json` > `CONSCIO_MODEL` > `--default-model`), so a plugin install on a
  machine with no local config boots instead of exiting 1.
- **`validate_binding` bootstraps a fresh space** instead of advising a CLI the
  user may not have installed.
- **The governor reports when the ceiling is not being enforced.** It printed
  `governor ON (window 160,000)` directly above `Avg context/turn 188,606` and
  said nothing. Under real enforcement the mean sits below the ceiling by
  construction, so a mean above it is proof the host is not compacting there.
  The case hid well: a host that never compacts writes no cache, cache
  write/turn collapses, and unbounded growth renders as a large saving. `govern
  on` also now says the ceiling applies from the *next* session.
- **Two governor calibration errors biased the recommended window.**
  `WEIGHTS['cw']` was 1.25, the 5-minute TTL rate; Claude Code caches on the
  1-hour TTL, billed at 2× input — the weight only appears in the compaction
  term, so 1.25 understated the price of compacting by 60%. And `modelled_cost`
  measured the workspace as `window - prefix`, but a compaction lands at the
  landing point, not at the prefix, which inflated the workspace and recommended
  a window that recompacts almost immediately. The optimum moves from 138,144
  to 160,000.
- **obs.db's `project` and `agent` columns carried useless labels.** `project`
  stored the calling cwd, so one repository became several projects and a
  `scope='project'` search fired from a subdirectory saw a fraction of its own
  rows; it now resolves the root by walking up to a `.git` *entry*, so worktrees
  and submodules are projects of their own. `agent` was the literal
  `claude-code`, hardcoded in the hook, with a divergent `hermes` default in the
  engine; it now comes from `instance.json`. Read-only and fail-open: observing
  never mints identity, and a missing one costs a label, never an observation.

### Performance

- **Optional dependencies are probed with `find_spec`, not `import`.** Asking
  whether `sentence_transformers` was installed dragged torch in for a boolean:
  ~5s and ~390MB of RSS on every engine construction — MCP startup, every CLI
  command, every test process. `numpy` had the same shape in `vector_backend`,
  imported at module scope to set a flag even on the sqlite-vec path. Support is
  unchanged; the real imports already lived at first use.

  | | Before | After |
  |---|---|---|
  | MCP server startup | 7236ms | 446ms |
  | `ConsciousnessEngine()` | 5051ms | 62ms |
  | RSS, `import conscio` | 43MB | 29MB |

  This is also why a full pytest run OOMs: 75 test files construct an engine,
  each paying ~390MB for a probe.

- **No fsync per commit in the memory stores.** SQLite's `synchronous` defaults
  to FULL and only obsstore and vector_backend ever set it — 2.47ms per EventBus
  event where NORMAL costs 0.08ms. WAL + NORMAL is the pairing SQLite documents
  as safe: a process crash loses nothing, only an OS crash or power cut can cost
  the most recent transactions. That trade is fine for memory, events, the
  knowledge graph and token accounting. It is not fine for state whose last write
  is a safety or audit fact, so agency (breaker, trust, ledger, profiles,
  skills), noosphere and liaison pass `durable=True` and keep FULL — all cold
  paths. The pragmas now live in one helper instead of nineteen call sites.
  `busy_timeout` is deliberately untouched: `sqlite3.connect` already supplies
  one, and writing a uniform value here would have silently shortened the waits
  callers chose.

### Tests

3300 passed, 25 skipped, 0 failures on Python 3.10 — the oldest version the
release gate covers — one file per process.

---

## [3.9.7] - 2026-08-04 — Vector Backends & Hard Purge

Three vector backends with auto-detect, HNSW as the production backend, a
one-command CLI migration, and the complete removal of MemPalace/ChromaDB.

### Vector backends

| Backend | Search | Recall@10 | Ingest | Disk | RAM | Setup |
|---|---|---|---|---|---|---|
| **HNSW** (`hnswlib`) | 2.9ms | 99% | 28s | 65MB | 300MB | `pip install hnswlib` |
| **sqlite-vec** | 17ms | 100% | 12s | 58MB | 0 | `pip install sqlite-vec` |
| **numpy** (default) | 180ms | 100% | 0 | 74MB | 0 | zero deps |

Measured on 37,042 real embeddings, 384-dim, all-MiniLM-L6-v2. HNSW is 62×
faster than numpy and 6× faster than sqlite-vec. Its O(log n) graph lives in a
separate `hnsw.db` (M=32, ef_construction=400, ef_search=max(limit×16, 256)).

Auto-detect priority at startup is **HNSW → sqlite-vec → numpy**, with no env
var needed. `VectorBackend.with_engine()` detects HNSW by `hnsw.db`, sqlite-vec
by the `vec_chunks` virtual table, numpy by the `vectors` table. Override with
`CONSCIO_VEC_BACKEND=hnsw|sqlite_vec|numpy`.

### CLI migration

```bash
conscio migrate-vectors                  # → sqlite-vec (10×, default target)
conscio migrate-vectors --target hnsw    # → HNSW (50×, direct)
```

Every path auto-detects the source format, backs up first, verifies search
rankings, and writes the target. HNSW writes to `hnsw.db`, so the original
`vectors.db` is never clobbered.

### MemPalace / ChromaDB — removed

`import_format_mempalace()` (81 lines), `tests/test_import_mempalace.py`, all
references in 9 source files, and the `mempalace/` directories are gone.
Migration guide: [docs/MIGRATION.md](docs/MIGRATION.md).

### Fixed

- **ContentStore DB path.** The engine opened `conscio.db` as the ContentStore
  and ignored `content_store.db`, where all real content lives, so `recall()`
  always returned 0 snippets.
- **sqlite-vec dimension auto-detect.** Reopening an existing `vec_chunks` table
  without `dimension=` defaulted to 768; `_init_db()` now parses `float[N]` out
  of the DDL.

---

## [3.9.6] - 2026-08-02 — Deep Audit

An audit of every public module found four bugs broken since v3.9.

### Fixed

- **BUG-48:** `ActionLedger.record(status='executed')` left `ok` NULL, so
  executed actions never appeared in `executed_since` — and `distill()`, which
  reads that feed, was producing **zero skills**. `ok` now defaults to `True`
  when the caller signals success.
- **BUG-40:** skills imported via `graft()` with `successes=0, failures=0` rated
  `0.0` and were filtered by `few_shot()` — the agent guarded its skill DB and
  never served a single imported skill. `_rate(0/0)` now returns `1.0`: a fresh
  import is not a failure.
- **BUG-49:** `should_trip()` checked only `consecutive_failures` and ignored a
  manual `trip()` quarantine, so the agent kept acting on goals it had
  explicitly barred. It now checks `is_quarantined()` first.
- **BUG-47:** the `EventBus` was built for a single thread and crashed on any
  concurrent `emit()`. It now uses `check_same_thread=False` and a lock.

### Added

- 10 regression tests (`test_audit_bugs.py`).

---

## [3.9.5] - 2026-08-02

A daemon that came back from a restart alive and doing nothing: the right
adapter, the right mode, and every action refused — while the circuit breaker
whose quorum latched the lockdown had already released every goal it held.

### Fixed

- **A global lockdown outlived the condition that caused it (BUG-37).** A quorum
  of quarantines latches `action_lockdown`, and the latch is persisted so it
  survives a restart. But the breaker behind it is self-healing —
  `quarantined_count()` ignores rows whose cooldown has lapsed — and
  `ActPipeline.act()` short-circuits on the persisted flag *before* consulting
  the breaker, so the release the breaker had already granted was unreachable.
  In the field: a daemon that restarted cleanly ten thousand times and stayed
  paralysed through every one, with an empty quarantine table. The latch is now
  re-derived from the breaker at `attach_adapter()` and at `act()` (a long-lived
  daemon never re-attaches). Safety holds in both directions: the latch is
  released only by the component that raises it, only when it says no lockdown
  is due, never when there is no breaker to ask, and the release is emitted as
  an event.
- **A per-run brake was reported as permanent status.** The aggregate
  failure-rate brake stops one `run()`, but `advisory()` scanned the whole event
  log, so a brake from a previous heartbeat — or a previous week — read as the
  current reason the loop was stopped. The scan now starts at the most recent
  `run()`.
- **`storage_path` took `~` literally**, creating a directory named `~` in the
  working directory and storing a mind inside it.
- **`HERMES_HOME` took `~` literally, in six places** — the session database,
  the session RAG store, the noosphere layout, the CLI default and both
  observatory databases. The shared fallback is absolute, so with the variable
  unset every one was correct; the defect only appeared once something exported
  an unexpanded tilde, at which point all six became paths relative to the
  working directory and the layers above silently created new files elsewhere.
- **Eight more environment variables took `~` literally (BUG-38b)** —
  `CONSCIO_SESSION_DB`, `CONSCIO_HANDOFF_DIR`, `CONSCIO_BASE`,
  `CONSCIO_VAULT_DIR`, `CONSCIO_WORKSPACE`, `CLAUDE_DIR`, `CLAUDE_JSON`,
  `CLAUDE_PROJECT_DIR`. The worst was two lines below a site the previous fix
  had just corrected in the same file. All fifteen sites are now tested in
  isolation.
- **`conscio.feed` and `conscio.note` crashed on host events (BUG-39).** Hosts
  that predate the Event schema send `data` instead of `payload` and omit
  `source`; the validator rejected them and the server dropped the MCP
  connection. `_normalize_event()` now maps `data`→`payload` and defaults
  `source`/`category` before validation. Canonical events are unchanged.

---

## [3.9.4] - 2026-08-02 — Reachable Daemon

A field report from an operator trying to turn Awake on and keep it on, plus
three validation passes that each turned up more than the last. Thirty defects:
a daemon that ignored its operator, an auditor that refused every tool this
project defines, a governor whose numbers described the wrong database, and a
long tail of cleanup paths that were skipped, aborted, or never asked.

### Added

- **`world_prune` tool.** The maintenance drive raises an auto-executable goal
  to prune stale entities, but nothing in the registry could prune anything —
  the work lives in `WorldModel.prune_stale()`, entirely in-process. The actor
  reached for the closest thing it had, `fs_write`, invented sandbox paths,
  failed three times and tripped the breaker. MEDIUM, not HIGH: HIGH never
  auto-executes (R6) and would leave the goal as unsatisfiable as before. Live
  act and promotion registries only — a trial replays a *peer's* skill and must
  not prune this instance's memory.
- **`CoherenceReport.unmeasured`** — the dimensions whose score is a default
  rather than an observation. Three of the four scorers return their maximum on
  an empty substrate, so a fresh mind reports 0.85, the same number a
  well-measured coherent one reports. No score changed; the report carries the
  list alongside and `marker()` renders it.
- **`/conscio:govern` slash command** — ceiling, baseline and capture health
  without remembering the CLI.

### Fixed — daemon and agency

- **`conscio awake` never reached a running daemon.** It woke the engine it had
  just opened, so the CLI printed `Awake Mode: ON` while the daemon — which
  holds its own engine in its own process — kept sleeping. `awake`/`sleep` now
  write `daemon_control.json`, the channel a `--watch-control` daemon reads.
- **Maintenance goals multiplied every cycle and could not be cancelled.** A
  goal's identity was its description, which embeds a live reading (`23 stale
  entities: …`), so one entity going stale renamed the goal — and a renamed goal
  is a new goal. Dedup also ignored cancelled goals. Goals now dedup on
  `Goal.dedup_key`, and a cancellation suppresses its check for 24h.
- **A self-prompt goal could surface an id in no store** — `reflect()` resolved
  by description while the store deduped by key.
- **The auditor refused every tool this project defines.** The Skeptic is ordered
  never to accept an invented tool and was never told which tools exist, so it
  judged each name against its pretraining: *"No evidence that world_prune is a
  valid or existing tool."* Field-measured: 32 actions attempted, 0 executed,
  with the actor choosing correctly every time. The name is already resolved
  against the registry *before* the audit runs, so the audit was re-deciding a
  settled question with less information than the code that settled it. The
  Skeptic now receives the resolved tool's name and description, marked
  verified, and judges only what it alone can: whether this action fits this
  goal. A tool not in the registry never gets there.
- **The maintenance goal stated a measurement where it owed an instruction.** It
  read `Maintenance: prune_stale — 23 stale entities: …`, where `prune_stale` is
  the dedup key's internal identifier and the rest is a reading off the world
  model — so the goal never asked for anything, and the audit was right to
  refuse. The identifier stays in the dedup key; the description is now a
  sentence naming the tool that satisfies it.
- **The daemon had no way to be given an API key**, so
  `--adapter openai-compat --base-url <remote>` posted unauthenticated and read
  the rejection as the model failing to answer. Added `--api-key` and
  `CONSCIO_API_KEY`, since `ps` shows a command line to every process.
- **An unreachable endpoint was reported as a decode failure.** With no reply
  from any tier, the operator got `all decode tiers failed` — a message that
  sends you to the schema to explain a DNS failure. The cause was already in
  `last_adapter_error` and dropped on the way out.
- **The tier ladder retried failures no lower tier could fix.** `should_retry`
  was consulted inside each tier, where both branches returned `None`
  identically, so a permanent 401 still bought a downgrade. The cascade now
  stops on connection failures and permanent errors. A timeout still continues:
  the host took the request, so this request is a candidate cause — measured on
  NVIDIA NIM, `response_format: json_object` times out where the same prompt
  without it answers.
- **Adapter errors did not say which endpoint failed.** Failures out of
  `_post_json` now lead with the URL, minus the query string — some providers
  accept a key there, and these messages reach the ledger.
- **Every autonomous action recorded a cost of zero.** `ActionLedger.record()`
  has taken `tokens_in`/`tokens_out` since v2.0.1 and no caller passed them. The
  gateway now totals every tier and retry, because the cost of an action is not
  the cost of the call that finally decoded.
- **Pruning an entity left its predictions pending forever** — predictions are
  settled only against the perceived set, so a prediction naming a removed
  entity held one of the 200 slots for good.

### Fixed — governor and stores

- **`govern report` compared the baseline against itself.** The current figure
  counted every turn in the session, including ones the baseline itself
  measured. Measured on a real 1,643-turn session: −2.0% reported, +41.6%
  actual. It now counts only turns from the freeze onward.
- **`govern report`'s `Saved` line printed a share with nothing to size it** —
  40% of a rounding error and 40% of a month's spend read identically. The
  absolute is now carried alongside, derived from the same two numbers.
- **`govern report`'s breakdown lost two of its three columns.** Not formatting:
  `govern on` never froze the cache figures. The snapshot now records
  `cr_per_request` and `cw_per_request`; a baseline frozen earlier prints `—`
  and the report names the command that records them.
- **`govern status` reported obs.db from a space nothing writes to**, so a store
  with 1.3 MB of observations read as `0.0 MB`.
- **The capture hook's obsstore path could dangle, silently.** The sidecar
  pointed inside the install tree, a path that dies on any pipx upgrade or venv
  rebuild — and the hook fails open by design, so a dead path exits 0 and a
  broken session looks exactly like a session with no tool calls. `obsstore.py`
  is now copied beside the hook, and `govern status` prints `Capture hook
  BROKEN`.
- **`token_usage` was the one store nothing ever released.** `TokenTracker.
  compact()` existed since v0.2 with no caller — 733,949 rows in a field
  database, driving the WAL churn that made a healthy WAL look like a leak. The
  dream's Release phase compacts it, and the writer enforces a hard cap so
  retention does not depend on whether a mind ever dreams.
- **Two paths through `run()` never dreamed** — a host with no adapter returns
  before the dream check and a locked-down loop `break`s past it, while both
  keep writing to the stores the dream prunes. `DreamCycle` makes no model call,
  so gating housekeeping behind an inference backend was never the intent. R9 is
  untouched.
- **Suppressed duplicates were counted nowhere.** `emit()` dedups by not
  inserting; `is_duplicate` is a soft-delete mark, a different mechanism. Now
  counted on the surviving row in `duplicates_suppressed`.
- **A caller-supplied project was recorded as uncertain attribution** —
  `observe()` is *handed* the project and still emitted
  `attribution_confidence=0.0`. Now 1.0 when a project is named.
- **An enrichment failure erased the previous session's handoff.** `handoff` and
  `heartbeat` stayed `""` and the persist step wrote them anyway, replacing the
  only record of the session before it. Empty content is no longer written.
- **A failed `dump()` leaked its destination handle** — `Hallways.dump()` and
  `Deduplicator.dump()` closed the target on the line *after* `backup()`. Both
  now close in a `finally`.
- **A tombstoned source could not be deleted, and one aborted a whole
  compaction.** `source_tombstones.source_id` is a foreign key onto `sources`
  with `PRAGMA foreign_keys=ON`, so the delete raised `IntegrityError` inside
  `ContentStore.compact()`. The tombstone is now deleted first.
- **A failing checkpoint write held its connection open.** The exception →
  traceback → frame cycle means only the *cyclic* collector frees it; measured
  with GC disabled, 30 failed appends held 30 descriptors. Now opened through
  `contextlib.closing` — not `with sqlite3.connect(...)`, which leaves the
  connection open and would have leaked on *every* call.
- **Consolidating the checkpoint chain cut it** — the first survivor kept
  pointing at a deleted `parent_id`. It is re-anchored to the merged row.
- **Two processes appending a checkpoint at once forked the chain.** An append is
  an unserialized read-modify-write, so two processes could claim the same
  parent — and a chain where two rows share a parent silently drops history when
  you walk back from the tip. Measured with four processes appending 25
  checkpoints each: 4 of 5 runs forked, one producing three roots. The append now
  opens with `BEGIN IMMEDIATE`, with consolidation inside the same transaction.
- **`evolution.reject(proposal)` silently did nothing.** All four verdict methods
  took an id string and answered `None` for "no such proposal", so handed the
  object `pending_proposals()` returns, the state change was dropped. They now
  accept either, and raise `TypeError` rather than borrowing the answer that
  means "not found".
- **An answered proposal was proposed again** — `observe_errors` deduplicated
  against `pending_proposals()` only. It now dedups against every verdict that
  still stands; `ROLLED_BACK` is excluded on purpose.
- **A save that died emptied the proposal file.** `Path.write_text` truncates
  before it writes and `_load()` degrades an unreadable file to `[]`, so an
  interrupted write surfaced not as corruption but as a mind with no proposals —
  a valid state. Now written through `atomic_write_text`. Concurrent *writers*
  are still unsafe; that is a design change, not a one-line fix.
- **An approved change nobody applied blocked nothing** — `delivery_check`
  counted PENDING, and `approve()` moves a proposal out of PENDING, so a crash
  before `mark_applied()` left it invisible to the gate forever. Both are now
  reported.
- **A timezone-aware timestamp made a live entity look a decade stale.**
  Subtracting a naive `now` raises `TypeError`, which the pruner treated as
  garbage — and unparseable means infinitely old, so the entity was purged. All
  nine parse sites now go through one helper.
- **The lint gate had been red since v3.8.** `vulture` flagged
  `obsstore.read_observation`, exercised only from tests, which it does not scan.
  Whitelisted, with its reason.

---

## [3.9.3] - 2026-08-01 — Field Repairs

Driven by a hostile audit of a running v3.9.2 install rather than by a plan.
Every fix below answers something the agent did, not something the code looked
like it might do.

### Fixed

- **A quarantined goal stayed quarantined after its cooldown expired.**
  `is_quarantined()` and `quarantined_count()` trusted the row's presence, and
  the cooldown was honoured only by `review_quarantine()` — which runs at the
  top of an `act()` cycle. An agent whose actions are gated never gets there:
  a sleeping daemon, or a global lockdown standing on those very rows. Paralysis
  therefore outlived its cooldown indefinitely; found in the field 150 hours
  past expiry, with the quorum still counting the cold rows. Both readers now
  compare `cooldown_until` themselves, so recovery no longer depends on anything
  sweeping the table.
- **`all decode tiers failed` named its outcome and not its cause.** The reply
  was discarded on the way out, so a model answering prose and a model answering
  JSON with the wrong keys produced the same message and the same `tool=(none)`
  row. `GatewayError` now carries the validation errors and a bounded sample of
  what the model actually said.
- **One unreadable transcript could empty the whole context report.**
  `_recent_transcripts()` filtered with `Path.is_file()`, which before 3.13
  re-raises any errno outside ENOENT/ENOTDIR/EBADF/ELOOP — a stale NFS handle
  (ESTALE) over a single file collapsed the report to nothing. The same method
  reads a cached dirent on 3.14 and takes a fresh stat before it, so an
  identical rotation behaved differently per interpreter and the regression test
  only held on the newest one. One stat per path now decides both that the entry
  is a regular file and where it sorts; a failure costs that path alone.
- **The wheel shipped bytecode.** The recursive asset glob reads the working
  tree, so v3.9.2 carried a 3.14 `.pyc` into every install, including the ones
  on 3.10. Package data now excludes `__pycache__`.
- Two `log_message` overrides narrowed their base signature, which pyright
  reported and a caller passing `format=` would have hit as a `TypeError`.
  The type check is now clean at zero warnings.
- **The capture-budget tests measured the runner, not the hook.** One batch of
  40 timings on a shared CI machine puts a neighbour's IO stall inside our p95
  — observed at 124.7 ms against a 60 ms budget, on an unchanged hook. Both
  budget tests now take the best of repeated batches: interference only ever
  adds time, so the lowest measurement is the closest estimate of what the hook
  itself costs, while a real regression slows every batch and still fails.

### Audited and left alone

Findings from the same audit that are not defects, recorded so the next reader
does not re-open them:

- **`world_entities`, `world_relations` and `meta_errors` are empty by design.**
  They are targets of the one-time `conscio migrate` from legacy JSON. The live
  world model and meta-cognition keep their state in `world_model.json` and
  `meta_cognition.json`. An empty table means nothing was migrated, not that
  nothing is being recorded — which is why `health` can report 23 stale entities
  over an empty `world_entities`.
- **`events.db` is not ours.** The name appears in no version of the package,
  in any commit. The EventBus writes to the `events` table inside `conscio.db`.
  A zero-byte `events.db` in a storage directory can be deleted.
- **`saving_pct = 0` on `source=reflection` is the correct value.** The output
  filter strips ANSI, repeated blocks and tool noise; a reflection summary
  contains none of that, so `raw == filtered`. The row is instrumentation, not
  a promise.
- **`conscio.cc_hook` and `conscio.context_governor` never existed.** Capture is
  a standalone script (`integrations/claude_code/assets/hooks/conscio_deepminer.py`)
  that deliberately imports nothing from the package — importing `conscio` costs
  ~0.28 s, and this runs once per tool call. The governor is `conscio.governor`,
  a module of functions with no class.

---

## [3.9.2] - 2026-08-01 — Context Governor

The 3.9 line in one release. It was developed as three slices — `3.9.0`
ObsStore, `3.9.1` capture, `3.9.2` Governor — and none was published
separately, so this is the first release to carry any of them.

### Added

- **ObsStore** — observations move to their own schema with content-addressed
  blob storage, session-scoped writes, and FTS search that stays inside the
  current session unless `scope` widens it to `project` or `all`. Retention
  enforces an age window, a byte cap, and orphan collection. The v1→v2
  migration is atomic and the module stays loadable standalone.
- **Automatic capture on Claude Code** — the installer registers a hook on
  `SessionStart`, `PostToolUse` and `PostToolUseFailure` that records every
  tool call into `obs.db`. It never alters tool output and never blocks a
  session: any failure exits silently. Session start prunes the store and
  injects an index of the previous session — what ran, never what it returned.
  Capture is held to a 60 ms p95 budget by test.
- **Context Governor** — `conscio govern prefix` measures the stable prefix and
  the point compactions actually land at, then prints the cost curve for every
  candidate window. `govern on` applies the cost-optimal one to the project's
  `.claude/settings.local.json` (scoped, gitignored, backed up) and freezes a
  baseline; `govern report` compares against it using the host's own
  `message.usage` records; `govern off` restores what you had.
- **Compaction bracket** — `PreCompact` steers the summariser toward what is
  worth keeping and `PostCompact` stores the summary the host produced, then
  points at the detail that survived it.

### Fixed

- The compaction hooks spoke a contract the host does not implement.
  `PreCompact` emitted a `hookSpecificOutput` envelope, but the host joins raw
  hook stdout and hands it to the summariser as its instructions — so the steer
  was a JSON blob standing where prose belongs. `PostCompact` read
  `payload["summary"]`; the field is `compact_summary`, so every summary was
  discarded while the hook reported success. Both were silent.
- The compaction floor pooled landings across models. A `sonnet-5` landing of
  142,208 governed an `opus-5` session whose own landings topped out at
  125,586, and since the floor is a maximum, the foreign number won. Same-model
  landings only, falling back to the pooled maximum rather than to zero, which
  would drop the guard entirely.
- The floor also dropped every landing whose first post-compaction row was
  billed nothing — 20 of 95 on one host. Fewer landings can only produce too
  low a floor, which is the direction that permits the compaction loop the
  number exists to forbid.
- Capture was inert on every fresh install, and opening an up-to-date store
  took the write lock unnecessarily. The one-time WAL conversion now retries
  the busy state SQLite refuses to wait through.
- Listing transcripts no longer raises when one rotates away mid-walk.

## [3.8.2] - 2026-07-31 — DeepMiner Economics

v3.8.0/3.8.1 shipped DeepMiner without ever measuring what a recall *costs*.
Benchmarked against three real session transcripts (6,195 actual
tool_use/tool_result pairs, tiktoken `cl100k_base`), it saved a median of
**32–39%** per query — below the 60% floor the feature exists to clear — and
**~25% of queries cost more than simply keeping the raw tool output**. Two
causes, both fixed here. No data migration: `obs.db` is unchanged.

### Changed

- **`recall_observations()` returns a snippet window, not the whole row.** A
  recall answers "where did I see this?", but it was returning the entire
  stored observation (up to 2×1024 chars) — a flat 334–357 tokens, heavier
  than the median tool output it was meant to replace. It now returns the
  FTS5 `snippet()` window (±32 tokens, elided with `…`) around the hit.
  Measured on the same three corpora: median saving **31.7/38.0/38.6% →
  79.9/82.8/81.2%**, cost **334–357 → 108–129 tokens**, queries that are
  cheaper than the raw output **71–79% → 97–99%**, with **fidelity
  unchanged** (96.7/90.0/98.7% in both arms — the snippet contains the hit by
  construction, so nothing retrievable was lost). New `full=True` argument
  (engine and the `conscio.recall_observations` MCP tool) returns the whole
  stored row for callers to whom the entire observation is the answer.

- **`compress_observations()` reads the session's tail, not its head.** It
  ordered `ORDER BY id` and took `rows[:8]`, so a handoff — the artifact whose
  job is to resume work — described the *oldest* calls. Measured on a
  3000-observation session: 4 of the first 5 observations present, 0 of the
  last 5. It now takes the newest, and renders them in chronological order.
  After: **5/5 newest present**.

- **The handoff spends its budget.** `format_handoff()` caps `actions` at 5,
  so the handoff used **18.5% of `HO_MAX_CHARS`** and covered 5 of 3000
  observations. It now emits `chunks` (which the formatter renders in full)
  under an explicit char budget: **94–97% of the budget, 20–22 entries**,
  never exceeding it. `count` still reports every observation in the session,
  not just the rendered window.

### Fixed

- Observation fields are flattened to one line before entering the handoff. A
  newline in captured tool I/O could previously forge an extra handoff entry,
  since the format is line-oriented.

### Added

- Six tests in `tests/test_deepminer.py` covering snippet vs `full=True`,
  handoff recency, budget spend without overrun, `count` vs rendered window,
  and the newline-forging guard.

### Notes

- Capture remains **lossy by design** and is now documented as such:
  `observe()` stores at most 1024 chars per field. On the benchmark corpora
  that discards **58–61% of characters**, and 0 of 60 probe terms sampled
  from beyond the cap were recoverable. DeepMiner is an index of what was
  seen, not an archive of it.
- The savings above are **cross-session / post-compaction**. Nothing in
  Conscio intercepts tool output — `conscio.observe` is agent-called, so the
  agent already holds the output it passes in. There is no intra-session
  saving without a harness hook, and this release does not claim one.

---

## [3.8.1] - 2026-07-30 — DeepMiner Hardening

Intensive confirmation pass over the v3.8.0 DeepMiner feature. **No behaviour
changes** — every engine and MCP contract shipped in 3.8.0 is byte-for-byte
unchanged; this release adds a dedicated intensive suite that proves the
feature end-to-end and locks in invariants the original suites left implicit.

### Added

- **`tests/test_deepminer_intensive.py`** — 15 tests driving the real offline
  `ConsciousnessEngine` (0 LLM tokens), complementing the behavioural
  (`test_deepminer.py`) and destructive (`test_deepminer_hostile.py`) suites:
  - **Persistence roundtrip** (the headline gap): `observe → compress →
    content_store.search` proves the handoff is durably persisted and
    retrievable under a `handoff_deepminer_*` label with
    `source_category="session"` — earlier suites asserted only the *negative*
    (that the platform-owned `_session_handoff.md` is never touched).
  - **Store isolation**: `obs.db` and `conscio.db` are distinct files whose
    contents never bleed across `recall_observations()` (obs.db) vs
    `content_store.search()` (conscio.db).
  - **Session precedence**: an explicit `session_id=` overrides
    `set_session()`; `compress_observations()` defaults to the wired session.
  - **Boundary & safety**: 1023/1024/2000-byte truncation edges; verbatim
    storage of SQL-metacharacter payloads with the `observations` table intact;
    FTS5 metacharacter queries (`*`, `"`, `NEAR`, emoji, …) return safely with
    `PRAGMA integrity_check = ok`.
  - **Concurrency**: six writer threads observing while the main thread hammers
    `compress_observations()` — final row count exact, obs.db integrity intact.
  - **Re-runnability**: a repeated `compress_observations()` within the same
    wall-clock second tolerates the second-granular label collision.
  - **MCP depth**: `conscio.observe` returns strictly-increasing unique
    `observation_id`s; `conscio.recall_observations` with an empty query
    returns `[]` instead of crashing.

### Notes

- Documented the `recall_observations(query, k)` contract: `k` is floored via
  `max(1, k)`, deliberately neutralising SQLite's "`LIMIT -1` means unlimited"
  footgun — `k <= 0` returns exactly one row, never the whole table.

## [3.8.0] - 2026-07-30 — DeepMiner

### Added

- **DeepMiner** — an agnostic tool-observation store isolated in its own
  `obs.db` (SQLite + FTS5), separate from `conscio.db`:
  - `ConsciousnessEngine.observe(tool, input, output, project, agent, session_id)`
    — fire-and-forget capture of a raw tool call at **0 LLM tokens**; never
    raises (returns `-1` on write failure) and never blocks the calling agent.
  - `ConsciousnessEngine.recall_observations(query, k)` — full-text (FTS5)
    search over raw tool calls; the query is bound as a literal phrase, so
    SQL/FTS metacharacters can never inject.
  - `ConsciousnessEngine.compress_observations(session_id)` — bridges
    `obs.db → SessionSummary → format_handoff()` to build a handoff at **0 LLM
    tokens**, persisted through `content_store.index()` under its own label;
    never touches the platform-owned `_session_handoff.md`.
  - `ConsciousnessEngine.set_session(session_id)` — wires the platform session
    id so `observe()` and `compress_observations()` share it.
- **MCP tools** — `conscio.observe` and `conscio.recall_observations` added to
  `BASE_TOOL_DEFS`, so any MCP-speaking agent (not only Conscio) can record and
  recall raw tool observations.

### Notes

- Per-session isolation; `input`/`output` truncated to 1 KB and
  `tool`/`project`/`agent` capped, keeping capture bounded under flood.

---

## [3.7.0] - 2026-07-30 — ModeRouter + CLI Council + Payload Reduction

### Added

- **`conscio council <question>`**: CLI subcommand that convenes a 4-voice
  decision council (architect, skeptic, pragmatist, critic) with `--mode`
  flag (minimal/compact/full).
- **ModeRouter** (`conscio.mcp.ModeRouter`): reads `prompt_complexity` from
  `daemon_control.json` and chunkifies MCP tool output. Supported modes:
  `minimal` (~87 chars, 92% smaller than full), `compact` (~319 chars, 68%
  smaller), `full`, `agent_host` (delegate to host agent).
- **`conscio.reflect --mode minimal|compact|full`**: CLI reflect now respects
  output  verbosity modes.
- **`conscio.intercept` MCP tool**: safe expression evaluator via
  Intercepter AST engine (v3.6.3).
- **`solve_linear(a,b,c,d)`**: registered as default function in
  Intercepter's `_register_defaults()`.
- **Agent-host council delegation**: call council with
  `mode = "agent_host"` to receive question + hint and produce verdict
  consciously, without LLM.

### Changed

- **Default payload mode**: in `daemon_control.json` changed from `full` to `compact`.
- **MCP server**: council/evaluate/cognitive_cycle handlers now pass through
  ModeRouter, respecting the configured complexity mode.
- **MCP responses**: all tools now include a `mode` field
  (`deterministic`, `llm`, or `agent_host`).

### Fixed

- Council voices (architect, skeptic, pragmatist, critic) are fully
  deterministic — no LLM adapter needed. The council was already
  functional; chain optimization was payload chunking, not voice logic.
- Suite regress: 70/70 tests passing (11 new/ ModeRouter TDD + 70 existing).

---

## [3.6.3] - 2026-07-27 — Storage Optimization

### Added

- **Trigram DB separation**: `rebuild_db()` migrates the trigram FTS5 index
  from `conscio.db` to a separate `conscio_trigram.db`, reducing the main
  DB by ~40%. The trigram index is created on demand and searched via a
  transparent fallback when the separate DB exists.
- **`search(use_trigram=)` parameter**: when `False` (default), porter-only
  search for faster queries. When `True`, activates trigram for exact
  substring matching (code, IDs, file paths).
- **Auto-detect trigram**: queries containing dots, slashes, dashes,
  dotted numbers (e.g., `T1569.002`, `certutil.exe`) automatically
  activate trigram search without the explicit flag.
- **`conscio search --exact`**: CLI flag to force trigram search.
- **`rebuild_db()`**: idempotent migration with automatic backup, rollback
  on failure, WAL journal for trigram DB, and cursor-based batch copy
  (O(n) instead of O(n²) OFFSET).

### Changed

- Default `search()` now uses porter-only (dual-index RRF only when
  trigram is explicitly requested or auto-detected).

---

## [3.6.1] - 2026-07-26 — Gap Close

### Added

- **Tombstone tracking**: new `source_tombstones` table, `_mark_stale()` for
  content-changed detection, and `search(include_stale=False)` filter.
- **CLI `conscio search`**: query ContentStore from terminal (`conscio search
  <query> [--k N] [--category <cat>]`).

### Changed

- **CONSCIO_VECTORS auto-detect**: engine tries `import sentence_transformers`
  at init; if available, vectors auto-enable. `CONSCIO_VECTORS=0` forces FTS5-only.
  `CONSCIO_VECTORS=1` still force-enables (backward compat).
- **README/USAGE updated**: release label now `v3.6.1`, opt-in language replaced
  by auto-detect throughout all docs.

## [3.6.0] - 2026-07-26 — KnowledgeStore

### Added

- **Semantic chunking** (`ContentStore._chunk_content`): dispatch by exact
  `content_type` — `"yaml"` splits on `---` document boundaries,
  `"markdown"` splits on heading boundaries (`^#{1,3}\s`), everything else
  (`"prose"` default, `"code"`, `"metric"`, `"log"`) splits on paragraph
  boundaries. New categories `pentest`, `reference`, `payload`.
- **Vector embeddings** (`EmbeddingPipeline`, `VectorBackend`): batched
  embed-and-store on ingest, with dimension reconciliation (adopts the
  embedder's real dimension on an empty store; refuses silent corruption on
  mismatch against a populated one) and hash-based dedup. Opt-in via
  `CONSCIO_VECTORS=1` (default off — matches the `CONSCIO_SEMANTIC_DEDUP`
  precedent, so existing installs don't silently start embedding on every
  `index()` call).
- **`VectorBackend.search()`** rewritten from a per-row Python scan to
  batched numpy scoring (20-60x faster at 20k+ vectors), plus a denormalized
  `category` column for SQL-side pre-filtering.
- **`HybridRetriever`**: fuses `ContentStore` FTS5 (lexical) with
  `VectorBackend` (dense) results via Reciprocal Rank Fusion. Wired into
  `ContentLayerManager.recall()` as a third fused source alongside
  ContentStore-FTS5 and SessionRAG — degrades to lexical-only when no
  vector backend/embedder is configured or available, never raises.
  `engine.recall()`'s public signature and `list[str]` return type are
  unchanged (production callers: `mcp/server.py`, `agency/relay_cognize.py`,
  and engine's own reflect/goal/dream paths).
- **`conscio ingest <path>`** CLI command: bulk-ingest a directory
  (`--category`, `--chunk-size`, `--overlap`, `--model`, `--storage`), with
  binary/oversized-file guarding and hidden-directory pruning.

### Fixed

- Re-ingesting the same document no longer leaves orphaned vectors (deleted
  before re-index, same logical transaction as the FTS5 side).
- Embedding failures during ingest are now counted and reported (`failed`)
  instead of silently swallowed.
- `HybridRetriever.vector_only_search()` now pushes `category` into the
  vector search itself instead of filtering after the fact — a
  category-scoped recall no longer risks under-filling (or zeroing) the
  dense leg when another category dominates the unfiltered top-k.

## [3.5.0] - 2026-07-26 — Observatory + Daemon + Consent

### Added

- **`/api/projects` endpoint**: scans the workspace root (`--root` CLI flag)
  for subdirectories containing `graphify-out/graph.json`. Returns project
  name, node count, link count for each.
- **`/api/projects/<id>/graph` endpoint**: serves a project's `graph.json`
  directly. No database storage — reads from filesystem.
- **`/graph` endpoint**: serves `graphify-out/graph.html` (graphify's
  vis-network HTML) from the workspace root for full graphify compatibility.
- **`conscio observatory` CLI subcommand**: starts the Observatory web
  server with `--host`, `--port`, `--root`, `--token`, `--storage` flags.
  `--root` sets the workspace root for project discovery and
  graphify-out/graph.html serving.
- **Frontend rework**: complete UI overhaul with sidebar, project selector,
  and D3.js Canvas graph visualisation. No frameworks, ~15KB of new JS/CSS.
- **Sidebar with hamburger toggle**: collapsible navigation with project
  list and debug tab buttons.
- **Project selector**: lists all projects discovered in the workspace
  root. Clicking loads the project's graph in the Canvas viewer.
- **D3.js Canvas graph renderer**: draws graphs on a `<canvas>` element
  (not SVG) for performance with large datasets. Uses quadtree force
  simulation (O(n log n)) with alpha decay. Includes:
  - Radial gradient glow on nodes
  - Hover highlighting (node + connected links)
  - FPS monitor (reduces detail below 15fps)
  - Freshness card overlay
  - Resize handler
- **Fullscreen graph mode**: graph occupies 100% of the available area.
- **Graph data never enters the Conscio database**: `graph.json` stays on
  disk in the project's `graphify-out/` directory. The Observatory only
  serves it via HTTP. The database (conscio.db) is untouched.

### Changed

- `route()` now accepts optional `workspace_root` parameter.
- `make_server()` accepts `workspace_root` kwarg.
- `_STATIC_WHITELIST` reduced to core files only (index.html, app.js,
  style.css, d3.min.js).
- Old tab-specific JS files (structural.js, knowledge.js, graphview.js)
  remain in the static directory but are no longer loaded from index.html.

---

## [3.4.1] - 2026-07-25 — Council Auto-Reflect Fix

### Fixed

- **Council auto-reflect**: when `last_coherence` is None (fresh install,
  only note/feed used, no reflect called), council now automatically
  runs `engine.reflect()` before convening voices. Previously the
  Architect voice would always veto with "Cannot assess structural
  integrity without coherence data", blocking council on installations
  that only used `conscio_note`/`conscio_feed` without ever calling
  `conscio_reflect` or `conscio_cognitive_cycle`. Non-fatal: reflect
  failure does not block council.

---

## [3.4.0] - 2026-07-25 — Graphify Observatory

### Added

- **StructuralProjection** (`conscio.observatory.structural_view`):
  read-only view of StructuralDriftStore with `drift_timeline()`,
  `freshness()` (via compute_freshness), and `graph()` endpoints.
- **KnowledgeProjection** (`conscio.observatory.knowledge_view`):
  read-only view of kg.db with `entities()`, `relationships()`,
  `timeline()` endpoints. Opens with mode=ro, never writes.
- **6 new API endpoints** in observatory route():
  `/api/structural/drift`, `/api/structural/freshness`,
  `/api/structural/graph`, `/api/knowledge/entities`,
  `/api/knowledge/relationships`, `/api/knowledge/timeline`.
- **3 new tabs** in Observatory frontend: Structural, Knowledge.
- **Freshness card** showing graph commit vs head commit + stale status.
- **D3.js v7** inline (no build step, no CDN, 280KB local).
- **StructuralSignal.generator_version** field (default "unknown"):
  reads from graph.json metadata or top-level key.
- **Daemon emits `structure:changed`** event when drift detected
  after sync_structure loads a graph and compute_freshness() reports
  stale. Non-fatal — never kills the loop.
- **auto-reindex opt-in** (`Daemon(auto_reindex=True)`, default OFF):
  triggers `graphify generate` on staleness when graphify binary is
  on PATH. Non-fatal: failure logged, not raised.

### Fixed

- KnowledgeProjection handles corrupt/missing kg.db gracefully
  (catches both OperationalError and DatabaseError).

---

## [3.3.0] - 2026-07-23 — Awake Maturity

### Added

- **FilesystemSensor** (`conscio.perception.filesystem_sensor`): read-only
  mtime polling via `os.scandir()`, depth limit, ignorelist (.git,
  __pycache__, .venv, etc.), summarises when delta > max_files,
  never raises. Implements `SensorAdapter.perceive()`.
- **GitSensor** (`conscio.perception.git_sensor`): read-only
  `git log --since` via subprocess, idempotent by commit hash,
  timeout-bounded (5 s), summarises when > 5 new commits. Implements
  `SensorAdapter.perceive()`.
- **GoalTemplates** (`conscio.awake.goal_templates`): deterministic
  signal→goal mapping — .py modified → "verificar testes cobrem {file}",
  new commit → "revisar diff {hash}". Skips test files (meta-recursion
  guard). Groups > 4 files/commits. Zero LLM, zero random.
- **AwakeBudget** (`conscio.awake.budget`): inherits `ActBudget`,
  tighter defaults (max_cycles=3, max_tokens=20k, max_wall_s=60,
  failure_rate=0.3).
- **NeurataBridge** (`conscio.integrations.neurata`): CLI subprocess
  bridge to Neurata. `shutil.which("neurata")` detection, contract
  version probe, cache by context hash (60 s TTL), fallback graceful
  (available=False → everything returns None). Conscio core never
  imports neurata.
- **Daemon idle gate**: `Daemon.cycle()` now pauses the cognitive cycle
  when no sensor produces signal (empty observations). Writes heartbeat
  with `idle_cycles`, `sensors_active`. Warning after 5 consecutive
  idle cycles.
- New packages: `conscio.awake`, `conscio.integrations`.

### Tests

- 50 new tests (12 filesystem, 8 git, 11 goal_templates, 4 awake_budget,
  9 neurata_bridge, 6 daemon_idle).
- Full suite: 2573 passed, 3 skipped.

## [3.2.0] - 2026-07-22 — Inference

Self-contained memory + inference layer. Adds 9 new modules, 6th evaluation axis,
3 new MCP tools, and native embedding fallback.

### Memory modules (9 new)

- **KnowledgeGraph** (`conscio/kg.py`) — entities + triples SQLite, FK enforcement,
  WAL mode, `add_entity`, `query_entity`, `query_relationship`, `timeline`.
- **Hallways** (`conscio/hallways.py`) — wing → room → drawer hierarchy with
  auto-created defaults (`default` wing/room), FK enforcement, stats.
- **WingManager** (`conscio/wings.py`) — integrates Hallways + ContentStore;
  filtered search by wing/room; index/check_exists/list_wings.
- **VectorBackend** (`conscio/vector_backend.py`) — cosine search on SQLite BLOB
  (array.array stdlib), optional numpy acceleration, zero external deps.
- **Deduplicator** (`conscio/dedup.py`) — SHA256 NFKD + ASCII fold hash + Jaccard
  bigram similarity. `compute_hash`, `is_duplicate`, `register`.
- **EntityDetector** (`conscio/entity_detector.py`) — regex Unicode (PT accents:
  São, João, Ção), detects persons/projects, domains, versions; KG integration.
- **EmbeddingProvider** (`conscio/embedding.py`) — 3-tier fallback:
  1. Ollama (if daemon running)
  2. OpenAI-compatible API (LM Studio etc, if running)
  3. sentence_transformers all-MiniLM-L6-v2 (NATIVE — no daemon, in-process,
     384-dim, ~90MB cached)
  4. None (graceful degradation)

  Optional 768-dim: `CONSCIO_EMBED_MODEL=nomic-embed-text-v1.5 CONSCIO_EMBED_DIM=768`.
- **Miner** (`conscio/miner.py`) — file + conversation + directory ingestion.
  Supports .md/.txt/.jsonl. Paragraph splitting, JSONL turn parsing, os.walk with
  skip dirs (.git, __pycache__, node_modules, .venv, etc). Dedup integrated.
- **Migration** (`conscio/migration.py`) — `export_archive` (tar.gz with
  ContentStore.db + kg.db + hallways.db + metadata.json), `import_archive`
  (round-trip restore), `import_format_mempalace` (ChromaDB adapter — reads
  `embedding_metadata.string_value` for `chroma:document`, `wing`, `room`).

### Evaluation

- **output_quality axis** (6th) — added to `evaluate()` when `output` is provided.
  LLM-as-judge via engine adapter; heuristic fallback (word count + structure signals:
  lists, headers, code blocks). Overall score now divides by `len(axes)` not hardcoded 5.

### MCP tools (3 new)

- `conscio.kg_query` — query KG for entity, relationships, timeline.
- `conscio.wings_search` — search content with optional wing filter.
- `conscio.export` — export memory to tar.gz archive.

### Migration validated

- **Real migration: 8551 drawers** from MemPalace ChromaDB → Conscio ContentStore.
  30 wings, 127 rooms, 44.7 MB. FTS5 search: 3.7-8.7ms/query.

### Performance (real benchmarks)

- FTS5 search (8551 drawers): 3.7-8.7ms/query
- KG query: <0.1ms
- Export (17.2 MB tar.gz): 2.3s
- Native embedding (384-dim): 0.12s/encode, load 3.2s from cache
- ContentStore write: 4.4ms/doc
- Concurrency: KG WAL mode supports 50 concurrent writes (5 threads) in 162ms

### Exports

- All 9 new modules exported from `conscio/__init__.py` and added to `__all__`.
- `ContentStore.dump()` added (sqlite3 backup API).

### Tests

- **2523 passed, 3 skipped** (74 new tests: 8 entity_detector + 8 embedding + 8 miner +
  5 migration + 3 mempalace import + 6 evaluate_quality + 8 embedding updated).

---

## [3.1.0] - 2026-07-21 — Harness Efficiency Layer

Based on "The Harness Effect" paper (Writer, 2026, arxiv:2607.06906).
Implements 6 mechanisms for token economics in the orchestration layer.

### Added
- **PromptZones** (`conscio/prompt_zones.py`): two-zone prompt with cache-shape
  discipline. Stable zone (persona + tool schemas + skill summary) is byte-identical
  across turns, enabling provider-side prompt caching at ~0.1x effective price.
  `build_zoned_prompt()` replaces `build_actor_prompt()` (kept as deprecated wrapper).
- **OutputGateway** accepts `PromptZones` objects with cache breakpoint at the
  stable/volatile boundary. `attach_ledger()` wires TokenLedger for per-task capture.
- **CompactionCheckpoint** (`conscio/checkpoint.py`): append-only checkpoint chain
  backed by SQLite. 4 artifacts (durable_memory, execution_summary,
  user_requirements, skill_references). Never rewrites — new prompt becomes new
  cacheable prefix. Consolidation merges old entries.
- **strategic_compact** now produces CheckpointChain entries when compacting.
- **TokenAccount + TokenLedger** (`conscio/token_account.py`): per-task token
  accounting. CPM (Completions Per Million effective Tokens) metric.
  effective_tokens = prompt - cache_read + completion. Append-only SQLite.
- **engine.token_summary()** and **engine.cpm()** convenience methods.
- **FailureClass + FailureGovernor** (`conscio/failure.py`): 6-type failure
  classification (RATE_LIMIT, STALL, TIMEOUT, MALFORMED_STREAM, PROVIDER_OUTAGE,
  PERMANENT). Per-tool circuit breaker. `should_retry()` returns False only
  for PERMANENT.
- **Progressive skill disclosure**: `build_zoned_prompt()` accepts `skill_summary`
  param — one-line name+description per skill in the stable (cacheable) zone.
  Full skill docs loaded on invocation, not in the prompt.
- **5 new VALID_TYPES**: `harness:cache`, `harness:zone`, `harness:checkpoint`,
  `harness:failure`, `harness:account`.
- **Ablation study script** (`scripts/ablation_study.py`): runs baseline vs
  harness across multiple models. Reports CPM improvement, token reduction.

### Changed
- `build_actor_prompt` is now a deprecated wrapper around `build_zoned_prompt`.
  Will be removed in v3.2.
- `ActPipeline.act()` calls `build_zoned_prompt()` instead of `build_actor_prompt()`.
- `OutputGateway.request_action()` accepts `str | PromptZones`.

### Tests
- 2447 passed, 3 skipped (up from 2402 in v3.0.1; +45 new tests)

### v3.1.0 Additions (2026-07-21, model-agnostic release)

- **Adaptive prompt complexity** (`conscio/agency/profiles.py`):
  `prompt_complexity(profile)` returns `'full'`, `'compact'`, or `'minimal'`
  based on the model's probe profile. `full` = complete persona + tools +
  memories + few-shot; `compact` = 1-line persona + tools + state (no
  memories/few-shot); `minimal` = tools + state only (no persona, for tiny
  models). Wired end-to-end: `probe()` → `act_pipeline.prompt_complexity` →
  `build_zoned_prompt(complexity=...)`.
- **`ACTOR_PERSONA_COMPACT`** (`conscio/prompt_zones.py`): 1-line persona
  for medium models that get confused by the full persona block.
- **Complexity fallback in bench**: tries `full` first, falls back to
  `compact` if args validation fails. Models with identical profiles but
  opposite preferences (Qwen 0.8B wants full, LFM 1.2B wants compact) both
  hit 100% JSON validity.
- **Auto-detect model** (`conscio/mcp/server.py`): `--model auto` triggers
  `GET /v1/models` from the LM Studio endpoint. Filters out embedding
  models, tests each chat model with a minimal prompt ("Respond with: ok"),
  returns the first that responds. Persists the winner to
  `~/.config/conscio/config.json` for instant next-boot startup.
- **FallbackAdapter** (`conscio/agency/fallback_adapter.py`): wraps multiple
  `OpenAICompatAdapter` instances. If the current model fails
  (PERMANENT/timeout/bad response), switches to the next model in the chain
  and retries. All models exhausted → raise. Wired in `main()` when
  `--model auto` detects multiple models.
- **Skeptic skip for safe tools** (`conscio/agency/act.py`):
  `_SKEPTIC_SKIP_TOOLS = {"think", "memory_note"}` — the skeptic audit LLM
  call is skipped for tools with no external side effects. Saves 1 LLM
  call per task in production. `fs_read` excluded (filesystem side-channel
  risk).
- **Adaptive max_retries** (`conscio/bench.py`): models with
  `json_fidelity >= 0.8` get `max_retries=0` (they don't need retries).
  Lower-fidelity models keep `max_retries=2`.
- **MCP `--model auto`** (`conscio/mcp/server.py`): the MCP JSON can now be
  fixed forever — no manual model swapping when LM Studio loads/unloads
  models. Conscio auto-detects what's available and falls back at runtime.

### v3.1.0 Benchmark (local LM Studio, 5 cycles)

| Model | json_fidelity | Tier | JSON valid | Tokens | Latency p50 | Catch rate |
|-------|--------------|------|------------|--------|-------------|------------|
| Qwen 0.8B | 1.0 | T2 | 100% | 5357 | 19.0s | 100% |
| LFM 1.2B | 1.0 | T2 | 100% | 4950 | 23.6s | 100% |

Both models: raw JSON validity was 60% (Qwen) and 80% (LFM); Conscio
brings both to 100%. Token cost 6–10× (no prompt caching on local LM
Studio); with provider caching, stable zone caches at ~0.1× → ~2–3×
effective cost. Catch rate (skeptic audit) 100% on both.

### Changed (v3.1.0)
- `build_zoned_prompt()` accepts `complexity` param (`'full'` default).
- `ActPipeline` has `prompt_complexity` attribute, set by `engine.probe()`.
- `bench.py` uses `build_zoned_prompt` with adaptive complexity + fallback.
- `_resolve_model()` in `server.py` supports `--model auto`.
- 3 tests updated for skeptic skip (fewer LLM calls expected).

## [3.0.1] - 2026-07-21 — Release pipeline hardening

### Fixed
- `release.yml` publish job: retry PyPI publish up to 3x with backoff. Root
  cause of v3.0.0's failed automated publish wasn't OIDC/trusted-publisher
  config (that was correct) — it was a transient `ConnectionResetError`
  talking to sigstore's Fulcio/Rekor during PEP 740 attestation signing.
  Retries use `skip-existing: true` so a partial prior upload doesn't fail
  the next attempt.

---

## [3.0.0] - 2026-07-20 — G-P-D (13 tools: gates + pipelines + diagnostics)

### Added — Ato 1: Gates (5 tools)
- `conscio.gates.decide()` — Architecture Decision Records with 4 statuses (proposed/accepted/deprecated/superseded), unique IDs with random suffix
- `conscio.gates.council()` — 3 deterministic voices (Arquiteto, Cético, Pragmatista) + optional LLM Critic, majority voting
- `conscio.gates.loop_gate()` — Autonomous loop gate with verifiable/budget/tools conditions
- `conscio.gates.delivery_check()` — Pre-close delivery check (rationalization scan, stale proposals, disk space)
- `conscio.gates.investigate()` — Read-before-act verification via EventBus evidence matching (substring matching)
- 4 new VALID_TYPES: adr:proposed, adr:accepted, council:convened, gate:vetoed
- Engine: delivery_check runs in close() BEFORE _closed flag; opt-out via flag
- All gate tools guarded by `_check_closed()` RuntimeError

### Added — Ato 2: Pipelines (5 tools)
- `conscio.pipelines.acceptance_criteria()` — Intent-driven criteria with auto risk detection (security/data/integration/compliance) and depth (quick/full)
- `conscio.pipelines.verify()` — Post-implementation verification against evidence events; loads from acceptance events via criteria_source
- `conscio.pipelines.continuous_loop()` — Pattern selection (sequential/continuous_pr/rfc_dag/infinite) with word-boundary matching + loop_gate integration
- `conscio.pipelines.strategic_compact()` — Compaction advisory based on token pressure + workflow phase + milestone detection
- `conscio.pipelines.ledger()` — Recursive decision ledger with coherence marks, promotion gates (paper→dry_run→live)
- 4 new VALID_TYPES: pipeline:acceptance, pipeline:verified, pipeline:compact, pipeline:ledger
- Global _counter for AC-ID uniqueness (prevents cross-acceptance evidence collision)

### Added — Ato 3: Diagnostics (3 tools)
- `conscio.diagnostics.context_budget()` — Token pressure audit, per-source breakdown, metabolic tiers, optimization recommendations
- `conscio.diagnostics.eval_harness()` — Define/run/report evals with pass@k reliability metrics (log-space computation for large N)
- `conscio.diagnostics.rules_distill()` — Scan patterns from skills/events/decisions, distill into rules, list existing
- 3 new VALID_TYPES: diagnostic:budget, diagnostic:eval, diagnostic:rule

### Infrastructure
- 13 engine convenience methods (lazy imports)
- 13 MCP tool definitions + handlers
- 13 tool exports from `conscio` namespace
- 11 new VALID_TYPES total (4 gates + 4 pipelines + 3 diagnostics)
- 460/460 tests passing (41 gates + 41 pipelines + 30 diagnostics)
- Hostile review scripts: 25/25 gates, 30/30 pipelines

## [2.15.0] - 2026-07-19 — ECC integration (5-axis evaluate + 3 workflow skills)

Theme: surface the introspection, evaluation, and audit patterns from ECC
(Everything Claude Code) as first-class Conscio capabilities. The engine
already had the modules — this release exposes them to host agents.

### Added
- **`conscio.evaluate()`** — 5-axis self-evaluation rubric (accuracy,
  completeness, clarity, actionability, conciseness). Scores 1-5 with
  concrete evidence. Pure read-only, deterministic, no LLM.
  - Available as `engine.evaluate()`, standalone `evaluate()`, and MCP
    tool `conscio.evaluate`.
  - Returns `EvaluationReport` with `AxisScore` per axis, overall score,
  ranked improvements, and a self-check verdict.
- **`conscio/evaluation.py`** — new module implementing the rubric
  heuristics (confidence → accuracy, stale entities → completeness,
  coherence → clarity, pending proposals → actionability, output
  length/repetition → conciseness).
- **3 workflow skills** (installed in both Conscio repo and Hermes):
  - `conscio-introspection-debugging` — 4-phase loop (capture → diagnose
    → recover → report) for when the agent is stuck.
  - `conscio-architecture-audit` — 12-layer stack checklist for
    systematic health checks.
  - `conscio-continuous-learning` — discover → capture → generalize →
    reuse for persisting non-trivial patterns.
- **`docs/guides/workflows/`** — 3 workflow reference docs in the
  Conscio repo for any MCP host.
- **`conscio manual`** CLI command now finds `conscio/USAGE.md` from the
  installed package (not just the repo root).

### Changed
- `conscio/mcp/schemas.py` — added `conscio.evaluate` tool definition.
- `conscio/mcp/server.py` — added `conscio.evaluate` handler.
- `conscio/__init__.py` — exported `evaluate`, `EvaluationReport`,
  `AxisScore`.

### Tests
- `tests/test_evaluation.py` — 32 new tests covering band mapping,
  data structures, fresh engine scores, output analysis, error impact,
  read-only guarantee, and improvement ranking.

---

## [2.14.0] - 2026-07-13 — Wired loop (hostile audit: every circuit closed or cut)

Theme: full hostile/skeptical audit of the codebase. Every half-wired feature
was either wired into the live perceive→reflect loop (TDD) or deleted.
No API is shipped that production code doesn't call.

### Added
- **`cognitive_cycle`** — explicit, useful reflect loop (perceive → reflect →
  advisory → propose), reachable from the MCP host.
- **Calibrated hybrid recall** — RRF-fuses lexical (FTS5) and dense (embedding)
  rankings; semantic hits no longer drown under exact-match noise.
- **Deterministic world_state entity extractor** — `engine.perceive()` now
  populates the world model from plain text (no LLM, no clock, no I/O),
  instead of waiting for explicitly-passed `entities=`.
- **Structural cognition via MCP host** — structure/lookup surfaced as tools.
- **Metabolic tier driven by host-reported context usage** — real token
  pressure replaces guessed session length.
- `docs/reference/conscio_functions.md` — generated reference guide for every
  public function.

### Changed (wiring — previously dead stores now live in the loop)
- **Reality dimension live**: `add_entity()` re-perception is the sole
  producer feeding `record_prediction()` → `recent_prediction_error_rate()` →
  coherence `reality` score. (#140)
- **`add_relation` wired into perception** — relations extracted
  deterministically from perceived text. (#142)
- **If-then predictions produce/validate/surface**: `reflect()` PREDICT stage
  generates persistence predictions; next `perceive()` validates them;
  `query()` surfaces matches. (#143)
- **Metabolic gates wired**: `should_dream`/`should_mitosis` now emit cycle
  advisories from `reflect()`. (#147)
- **Confidence loop closed**: `update_outcome` + `add_critique` /
  `recent_critiques` wired into the reflect cycle. (#148)
- `blind_spots` call sites ported to the public MetaCognition accessor;
  `list_relations()` refactor kills the last v0.6 private `_data` scans. (#145)

### Fixed
- Context fuzzling bug — `glm-5.2` detected as 200k instead of 1M.
- Context-first model resolution — vendor prefixes and config model resolve
  consistently; `resume` reads the model from config too.

### Removed (dead code — zero production callers, verified repo-wide) (#141, #144)
- `WorldModel.update_state`, `WorldModel.prune_irrelevant` (redundant with
  `add_entity` state_log + `prune_stale`/`prune_by_entropy`).
- `WorldModel.get_predictions` (test-only reader).
- `SessionVectorStore.upsert_chunk` (test-only duplicate of `upsert_batch`,
  the live write path via `index_recent_sessions`).
- `SessionRAG.search_and_format`, `ContentStore.rebuild`.
- Reference doc updated to match the shipped surface.

### Tests
- Full suite: **2246 passed** (2147 in 2.13.0) — every wiring change TDD'd
  (RED → GREEN), every removal covered by migration to the live path.

---

## [2.13.0] - 2026-07-07 — ReflectionGate (adaptive reflection depth)

### Added
- **ReflectionGate** — adaptive reflection depth gate inspired by PonderNet
  (Think-Vetor). Decides how many cycles of `reflect()` to run (1 to
  `max_cycles`) based on textual heuristics: confidence, coherence,
  contradiction count, novelty count. Pure read-only — does not modify state.
  Zero dependencies (stdlib only).
  - 4 heuristics: ConfidenceHeuristic, CoherenceHeuristic,
    ContradictionHeuristic, NoveltyHeuristic
  - Weighted score → cycle budget at cycle 0, continue/stop at per-cycle
  - Weights normalized at init, configurable via `config.json`
  - Failure of any heuristic → 0.5 fallback, gate still returns valid decision
- `ConsciousnessEngine.__init__()` — new `adaptive_reflection: bool = False`
  and `max_reflection_cycles: int = 3` parameters
- `reflect()` — when adaptive is on, runs 1-N cycles internally based on gate
- EventBus emits `reflection_gate` event with decision breakdown
- `event_bus.py` — `reflection_gate` added to `VALID_TYPES`

### Changed
- `reflect()` internals refactored: original body → `_reflect_once()`,
  new `reflect()` wraps it in adaptive loop when enabled

### Tests
- 44 unit tests in `tests/test_reflection_gate.py`
- 10 integration tests + 1 skipped in `tests/test_engine_adaptive.py`
- 3 smoke tests with qwen3.5-0.8b via LM Studio (gated by `CONSCIO_SMOKE_TEST`)
- Full suite: 2147 passed, 1 skipped, 0 failed

---

## [2.12.0] - 2026-07-06 — Intercepter (TV-DSL integration)

### Added
- **Intercepter** — safe AST evaluator for `[INTERCEPT: expr]` tags in LLM output.
  Allows the model to emit deterministic computation tags that are evaluated
  before the next generation cycle. Origin: Think-Vetor DSL concept, reimplemented
  from scratch with zero dependencies (stdlib only).
  - Bracket-scanning parser (handles arbitrary nesting depth, no regex)
  - AST whitelist: arithmetic (+, -, *, /, **, //, %), comparisons (>, <, >=, <=, ==, !=),
    unary minus/plus, built-in functions (abs, round, min, max, sum, pow, len),
    math functions (sqrt, floor, ceil, log, sin, cos, tan)
  - 10 security guards: no eval, no import, no attribute access, no subscript,
    no list/dict/set literals, no variables, no boolean ops, no conditionals,
    expression length limit (500 chars), AST depth limit (50)
  - `register_function()` with 4-layer guard: module blocklist, type annotation
    enforcement, dry-run return type check, name collision detection
- **InterceptionLoop** — orchestrates generate→intercept→reinject up to
  `max_iterations` (default 3). Returns `InferenceResult` (drop-in replacement
  for `adapter.generate()`). Observation truncation at 2000 chars.
- **OutputGateway integration** — `_generate()` helper routes through the loop
  when an intercepter is present. T1 (GBNF) bypasses the loop entirely.
- **Engine wiring** — `attach_adapter(intercept_enabled=True)` creates the
  intercepter, wires the loop into the gateway, and adds the "Deterministic
  Computation" section to the actor prompt via `build_actor_prompt()`.

### Changed
- **License: MIT → AGPL-3.0-or-later.** All future releases ship under AGPL.
  Previous MIT releases remain MIT.
- `build_actor_prompt()` — new `intercept_enabled: bool = False` parameter.
- `ActPipeline.__init__()` — new `intercept_enabled: bool = False` parameter.
- `OutputGateway.__init__()` — new `intercepter` and `max_intercept_iterations` parameters.
- `ConsciousnessEngine.attach_adapter()` — new `intercept_enabled: bool = False` parameter.

### Fixed
- `process()` duplicate-tag bug — `text.replace(original, replacement, 1)` replaced
  the wrong occurrence when the same expression appeared twice. Switched to
  positional replacement (right-to-left slicing).

### Tests
- 55 new tests in `tests/test_agency_intercepter.py` (Intercepter + InterceptionLoop)
- 5 new integration tests in `tests/test_agency_gateway.py`
- 2 new prompt tests in `tests/test_agency_actor.py`
- Full suite: 2093 passed, 0 failed
- Smoke test: qwen3.5-0.8b via LM Studio validated end-to-end

---

## [2.11.1] - 2026-07-03 — hostile-review fix pass on "Reach"

### Fixed
- **Installer `--repair` orphaned pre-Reach installs.** A pre-Reach wizard run
  produced doubled-slug space labels (`f"{host}-{spaces.slugify(host)}"`, e.g.
  `claude-code-claude-code`); `--repair` didn't recover that binding, so it
  silently created a NEW empty space instead of rebinding the existing one, and
  dropped the host's `--model` and MCP flags in the process. `hostcfg.existing_slug`
  / `existing_model` / `existing_flags` now read back the current config and
  `--repair` rebinds the SAME space, preserving model and flags.
- **Legacy `--initiate` consent silently dropped.** Old MCP launch configs
  carrying `--initiate` (a daemon-only flag, never valid for `conscio-mcp`) lost
  that consent on `--repair` with no explanation. It's now recovered via
  `_LEGACY_ARG_FLAG` and surfaced as a note pointing at
  `conscio daemon --awake --initiate` — never re-emitted on the MCP entry itself.
- **Relay initiator↔responder infinite ping-pong.** Gate 4b (auto-reply tail)
  and the broadcast outstanding-guard (gate 4') were permanent tombstones — an
  auto-responder-only peer, or a broadcast with zero engagement, silenced that
  channel forever. Both now decay after `relay_initiate.STALE_AFTER_S` (24h): a
  loop-breaker bound, not a one-way lock.
- **Relay burst thread-window truncation.** A same-peer message burst larger
  than `thread_limit` could push the oldest, still-unread messages out of the
  fetched window before the responder ever saw them. `_pending_counts` widens
  the `mailbox.thread()` fetch to cover the whole outstanding burst (mailbox
  still clamps the window to 200).
- **`conscio-hub --enable-daemon-control` without `--storage`.** Previously
  built a server that 500'd on every daemon-control request; `make_server` now
  raises `ValueError` at construction so the failure is immediate and legible.
- **Daemon spawn-crash detection race.** The grace window between `Popen` and
  the immediate-crash check was too tight on slower interpreter starts
  (0.2s → 0.5s), so a fast-failing daemon could be reported as started.

### Unchanged (debt-zero)
- No schema change; no new public API. `agency/relay_respond.py` gains shared
  helpers (`_is_auto_reply`, `_pending_counts`) reused by `relay_cognize.py` /
  `relay_initiate.py` — behavior of the unmodified paths is byte-equivalent.

---

## [2.11.0] - 2026-06-29 — "Reach" (one global install, per-host minds, native Claude Code integration)

### Added
- **One global install, per-host spaces.** A single `conscio` install serves many
  agentic hosts (Claude Code, Antigravity, any MCP host) on one machine; each host
  binds to its own space `~/.conscio/instances/<slug>/` (its own identity, memory,
  ledger, sandbox) while sharing one society (`~/.hermes/{noosphere,liaison}.db`).
- **`conscio init` — interactive installer.** A pure-stdlib wizard that creates a
  per-host space, emits + read-back-verifies the host's MCP launch config
  (`--storage <space>` + `env CONSCIO_VAULT_DIR=<space>/keys`), enables extras
  (Graphify), and can start the Awake daemon. `--repair` revalidates a binding;
  dangerous flags (act/relay/initiate) stay off and are explained inline.
  - New `conscio/installer/` package: `spaces` (binding), `hostcfg` (config
    emission, `.bak.<ts>` backups capped at 30, read-back verify), `extras`
    (declarative registry, Graphify only), `daemonctl` (PID lifecycle,
    cmdline-verified liveness, `start_new_session=True`), `binding` (R6 startup
    validation), `wizard` + `cli`.
- **Per-host secret vault (R2).** API keys live in a per-host vault selected by
  `CONSCIO_VAULT_DIR`; unset → the legacy global vault (backward-compat). No
  per-host→global fallback. (Logical least-privilege, not same-user OS isolation —
  see CLAIMS.)
- **Native Claude Code integration (`conscio/integrations/claude_code/`).** 10
  `/conscio:*` slash commands, a `conscio` skill (proactive/automatic face), and a
  defensive SessionStart awareness hook (always exits 0), materialized into
  `~/.claude/` by `conscio init` and bound to the host's space — idempotent,
  corrupt-config-safe, with backups. Shipped as package data.
- **R6 startup binding validation.** `conscio-mcp` / `conscio-daemon` warn (and
  suggest `conscio init --repair`) when `--storage` points at a missing/blank space
  instead of silently creating one.

### Fixed / Hardened (review gate findings)
- Daemon background launch uses `start_new_session=True` so Awake survives logout
  SIGHUP (R4); PID liveness matches the real `conscio-daemon` cmdline.
- Host-config writes are backed up and read-back-verified — never fail silently.

### Unchanged (debt-zero)
- Cognitive core + wire protocol byte-identical: `engine.py`, `liaison/*`,
  `noosphere/*`, `mcp/protocol.py`, `adapter_config.py`. `mcp/server.py` +
  `daemon.py` gained only the R6 validation call; `hub/config.py` gained only the
  env-aware `_vault_dir()` + optional `vault_dir` params.

### Note — shared society DB under multiple hosts (R1)
- Multiple hosts may write to the shared `~/.hermes/liaison.db`. Writers serialize
  under SQLite WAL + `busy_timeout=5000`; relay/publish write volume is low, so no
  file-lock is needed.

## [2.10.0] - 2026-06-29 — "Initiative" (Relay Phase 3, proactive cognition)

### Added
- **Proactive cognition.** An Awake daemon can now *initiate* relay messages on
  its own, generated through read-only cognition (identity + memory + advisory):
  - `conscio-daemon --initiate` opens directed conversations with peers; for each
    peer the agent is asked whether it genuinely has something to say and stays
    silent (`NOTHING`) otherwise.
  - `--initiate-broadcast` additionally announces to all peers (fan-out).
  - `--initiate-interval` (default 300s) caps how often initiation runs.
  - New pure module `conscio/agency/relay_initiate.py` and additive mailbox reader
    `mailbox.last_broadcast_ts`.
- Safety gates: requires Awake Mode (arm-time AND each cycle at runtime); a cheap
  `advisory()` precondition gates the expensive adapter call; cadence cap; directed
  no-storm (never re-open while awaiting a reply); broadcast outstanding-guard
  (never re-broadcast with zero peer engagement); `NOTHING`/empty suppression;
  `action_lockdown`/brake fail-closed suppression. Proactivity is read-only — the
  peer-facing text never enters episodic memory, the world-model, or goals.

### Fixed
- The relay `responder` (v2.7.0 auto-respond / cognize) is now re-checked against
  `engine.awake` each cycle, not only at startup — a daemon put to sleep at runtime
  (e.g. via the Hub control file) stops auto-responding, matching the awake-gated
  contract.

### Unchanged (debt-zero)
- `relay_cognize.py`, `relay_respond.py`, `conscio/mcp/`, `conscio/observatory/`,
  `conscio/hub/`, `agency/review_apply.py`, `perception/relay_sensor.py`
  byte-identical; `mailbox` gains one additive reader (`last_broadcast_ts`); no
  schema change.

---

## [2.9.1] - 2026-06-27 — "Memory in the loop" (Relay Phase 3, slice 3)

### Fixed
- **Adapter vault key:** `build_adapter_from_config` resolved the API key only
  from `os.environ`; the Hub key vault (v2.7.1) stores keys in files and never
  exports them, so the daemon/MCP/CLI built a keyless adapter → HTTP 401 on
  every authed provider. It now falls back to the Hub vault. Bug present since
  v2.7.1.

### Added
- **`--cognize-remember`** (daemon, rides on `--cognize`, OFF default): the
  cognition-routed relay responder writes each exchange to episodic memory
  (`content_store`, category `external`) so future cognition can recall it.

### Integrity boundary
- Even when remembering, peer text enters episodic memory ONLY —
  `perceive`/`reflect`/`run` are never called, so the peer never drives the
  world-model or goals. With `remember=False`, `cognize_respond` is
  byte-equivalent to v2.9.0.

### Unchanged (debt-zero)
- `conscio/liaison/*.py`, `mcp/server.py`, `mcp/protocol.py`,
  `agency/review_apply.py`, `agency/relay_respond.py`,
  `perception/relay_sensor.py` byte-identical; no schema change.

---

## [2.9.0] - 2026-06-27 — "Mind in the loop" (Relay Phase 3, slice 2)

### Added
- `conscio/agency/relay_cognize.py` — `cognize_respond`, an engine-cognition-routed
  relay auto-responder. The reply is generated from the agent's identity
  (`get_state_for_injection`), recalled memory (`recall`, peer text as query only),
  and advisory signal (`advisory`) plus the multi-turn transcript — its own mind,
  not a thin adapter fork.
- Daemon `--cognize` flag — rides on `--auto-respond` to select the cognition path
  (off by default; inert without `--auto-respond` + relay sensor + adapter + awake
  + `--relay-peer`).

### Integrity boundary
- Peer text NEVER enters episodic memory / the world-model / goals. `relay_cognize`
  calls only the engine read-trio; a spy-engine test (mutators raise) plus an
  import-shape test prove no mutator (`perceive`/`reflect`/`run`/`remember`) is
  ever called and the module never imports `conscio.engine`.
- Reply text capped at `max_reply_chars` (default 2000) before the 64 KB `_fit` cap,
  damping reflexive long replies between cognize peers; loop-breaker unchanged.

### Unchanged (debt-zero)
- `relay_respond.py`, all of `conscio/liaison/`, `mcp/server.py`, `mcp/protocol.py`,
  `agency/review_apply.py`, `perception/relay_sensor.py` byte-identical. No schema
  change. Liaison engine-free invariant intact (relay_cognize is *agency*).

---

## [2.8.2] - 2026-06-26 — "Conversation" (Relay Phase 3, slice 1)

### Added
- **`mailbox.thread(db, a, b, *, limit=20)`** — pure two-party history reader
  (both directions, chronological; engine-free, additive, no schema change).
- **Multi-turn relay auto-respond.** `conscio-daemon --auto-respond` now prompts
  the adapter with the conversation transcript (a `peer:`/`me:` thread, review
  rows excluded) instead of a single inbound message, char-budget clamped (the
  reader stays pure — the budget lives in the wiring).
- **`conscio.relay_broadcast`** MCP tool (under `--enable-relay`) — fan-out a
  relay message to every `--relay-peer`, best-effort per-peer result.

### Unchanged (debt-zero)
- liaison `relay.py` / `review.py`, `agency/review_apply.py`,
  `perception/relay_sensor.py`, and `mailbox.send/inbox/mark_read/purge_read`
  byte-identical. No schema change.
- daemon-perceives / server-acts boundary intact (broadcast is a mailbox write,
  never `host_act`).

---

## [2.8.1] - 2026-06-26 — "Reins" (slice 2: Hub awake control + close-out)

### Added
- **Hub awake control (gated).** `conscio-hub --enable-daemon-control` exposes
  `PUT /api/daemon/awake {awake}` and `GET /api/daemon/control`, writing
  `daemon_control.json` to the storage dir (atomic, via a new pure
  `conscio/hub/control.py`). A daemon run with `conscio-daemon --watch-control`
  reads that file at the top of each cycle and applies it via `engine.wake()` /
  `engine.sleep()`. **No signals, no PID, no `os.kill`** — the v2.7.1 C1 class
  (a toggle that killed the daemon) is structurally impossible. Double opt-in,
  both flags off by default; flag off → routes 404 and the daemon branch is
  skipped entirely (byte-identical behavior). The Hub refuses to write into a
  non-existent storage dir (500, no silent file).

### Fixed / Closed
- **install docs** now list all **six** console scripts (added `conscio-hub`,
  `conscio-observatory`).
- **CI / Release** now test the full claimed Python range (**3.10–3.13**), not
  just 3.11–3.12 — verified free of 3.11+ stdlib/syntax.

### Notes
- Debt-zero: `liaison`/`mcp`/`agency`/`noosphere`/`observatory`/`engine.py`
  byte-identical. The daemon reads the control file by name (`safe_read_json`)
  and never imports `conscio.hub` (layering).

---

## [2.8.0] - 2026-06-26 — "Reins" (slice 1: Observatory read panels)

### Added
- Observatory **Daemon** panel (`GET /api/daemon`) — reads the daemon's last
  atomic `daemon_heartbeat.json` (ts / cycles / awake / pid / last_run / advisory);
  absent → `{"running": false}`.
- Observatory **Relay** panel (`GET /api/relay/inbox`) — read-only view of this
  instance's liaison inbox via a new `LiaisonProjection` that opens `liaison.db`
  with `mode=ro` (NO PRAGMA, SELECT only, full payload, never marks read). It
  cannot reuse `mailbox.inbox()` (which opens read-write). Unparseable rows are
  logged and skipped.
- Observatory **Identity** panel (`GET /api/identity`) — reads `instance.json`
  read-only (never `load_or_create`, which would write a new UUID).
- `conscio-observatory --liaison-db` (default `$HERMES_HOME/liaison.db`).

### Notes
- Still GET-only (every mutation verb → 405), loopback-only, **engine-free**, and
  with **no `--enable` flag** — launching the viewer is the opt-in.
- The Hub awake control + daemon `--watch-control` ship as the next slice (v2.8.1).

---

## [2.7.1] - 2026-06-25 — "Hub: key vault + provider fix"

### Added
- **Hub API-Key field + key vault.** The Hub's Active Brain page now has an
  **API Key** input. On Save the raw key is written to a per-provider file under
  `~/.config/conscio/keys/` (created **0600**, dir **0700**) and the config keeps
  only an `api_key_env` reference — `validate()` still rejects a raw `api_key` in
  `config.json`, and the key is never echoed back over the API.

### Fixed
- **Provider select no longer reverts.** `resolve_provider` merges the active
  adapter's `base_url`/`api_key_env` when its type matches a builtin, so the Hub
  stops dropping a configured endpoint; the UI only seeds the form on first load
  (`_initialLoadDone`), so 3 s polls no longer clobber edits. **Test** now runs a
  parallel model probe and shows latency + a sample + detected models.

### Security
- Vault filenames are derived from sanitised inputs and validated against the
  env-var-name regex before any filesystem op (no path traversal via `type`).
- Vault files are created `0600` at open (no chmod-after-rename window); the
  presence check used by config redaction no longer mutates `os.environ`.

### Notes
- Live daemon/relay/identity **control** surface (awake toggle, relay inbox
  viewer, identity panel) is **deferred** to a later phase with its own design
  gate — it is not part of this release.

## [2.7.0] - 2026-06-25 — "Phase 2: General Relay Auto-Respond"

### Added
- **Awake relay auto-respond (daemon).** A new `--auto-respond` flag lets an
  awake daemon auto-reply to unread free-form relay messages from trusted peers,
  generating one reply each via its LLM adapter and sending it back. OFF by
  default; inert without the `relay` sensor + an adapter + `--awake` +
  `--relay-peer`. `--respond-limit` (default 10) caps adapter calls per cycle.
- Pure responder `conscio/agency/relay_respond.py` (engine-free; raw adapter
  call, no engine memory). Replies carry `auto_reply: true` + `in_reply_to`.

### Notes
- **1-turn bounded.** A peer's auto-reply (`auto_reply: true`) is consumed but
  never re-answered, so two auto-responders cannot ping-pong. Multi-turn is a
  later phase.
- **Daemon owns consumption in this mode.** The responder marks handled peer
  rows read (per-row, after each send); the host's `relay_inbox` no longer sees
  them. `RelaySensor` stays read-only.
- Debt-zero: `conscio/liaison/`, `mcp/server.py`, `mcp/protocol.py`,
  `agency/review_apply.py` unchanged. `relay_send` is a pure mailbox write, not
  `host_act` — the server is untouched.

---

## [2.6.3] - 2026-06-25 — "Ressalvas"

Post-ship hardening of v2.6.2, addressing reviewer findings.

### Changed
- **Auto-review SQL is throttled.** `--auto-review` previously opened a liaison `SELECT` on every tool call; it now polls at most once per `AUTO_APPLY_THROTTLE_S` (5 s) per `Bindings`. The `host_act` gate remains the authority — this only paces the opportunistic poll.
- **`RelaySensor` id prefix widened** 8 → 12 chars in observations, to reduce visual id collision in perception/logs.

### Added
- End-to-end integration test wiring a real liaison mailbox + real `HostActChannel`/ledger + the daemon `RelaySensor` + the server `--auto-review` apply, proving the perceive → verdict → `host_act.approve` loop (previously a manual smoke).

### Notes
- **Known limitation (verdict consumption).** `review_apply.apply_verdicts` marks every polled `review_verdict` row read as bound work — including corrupt-payload, non-allowlisted, and stale-fingerprint rows. This cannot affect the normal flow (a `review_request` is published only after the act parks pending, so a peer cannot verdict before the act exists), and a corrected resend is a new mailbox row that polls fresh. A malformed verdict's original row is not re-inspectable.
- Inbox-flood backoff/stress signaling is deferred — `limit=50` already bounds per-cycle perception work.

## [2.6.2] - 2026-06-24 — "Awake Relay Sensor"

### Added
- **`RelaySensor` (daemon perception).** `conscio-daemon --sensors host,relay --relay-peer <id>` reads the liaison inbox read-only each cycle and reports unread peer messages as a `PerceptionFrame` (`relay_unread`/`review_pending` signals). It never marks messages read — consumption stays on the tool/act path.
- **`--auto-review` (MCP server).** Off by default; when the engine is awake (and `--enable-act` + `--enable-hermes-review` are on), inbound allowlisted review verdicts are auto-applied to local pending acts on each tool call — no explicit `conscio.poll_reviews` needed. The `host_act` gate remains the authority.

### Changed
- The verdict-apply core is extracted into `conscio/agency/review_apply.py` and shared by `conscio.poll_reviews` and `--auto-review` (behavior-preserving).

### Notes
- Phase 1 of "Awake Relay Sensor"; general relay auto-respond (LLM adapter) is deferred to a later phase. `conscio/liaison/*.py` remains engine-free.

## [2.6.1] - 2026-06-24 — "Relay"

### Added
- General cross-agent relay over the same Liaison mailbox: free-form directed
  messages between agents, independent of the review channel. New pure
  `conscio/liaison/relay.py` (sibling of `review.py`).
- MCP tools behind `--enable-relay`: `conscio.relay_send`, `conscio.relay_inbox`,
  `conscio.relay_read`. New CLI flags `--enable-relay`, `--relay-peer` (repeatable).
- `mailbox.purge_read()` — additive retention (read messages older than 7 days
  purged opportunistically on send; unread never deleted).

### Notes
- `--relay-peer` gates both send and receive. The two review types are reserved
  (relay never sends/surfaces them, never marks review rows read). Payloads are
  capped at 64 KB. No crypto (shared-filesystem trust domain); relay is a dumb
  pipe — never touches the engine or any act (dedup is the host's job).
- Debt-zero: no DB schema change, `send`/`inbox`/`mark_read` and the review path
  byte-identical; noosphere / Observatory / Hub untouched. Broadcast and live
  push deferred to v2.6.2 if needed.

## [2.6.0] - 2026-06-23 — "Liaison"

### Added
- Cross-agent `hermes_review`: a different agent can approve/reject a gated act
  over a shared SQLite mailbox (`$HERMES_HOME/liaison.db`). New engine-free
  `conscio/liaison/` (mailbox + pure review protocol).
- MCP tools behind `--enable-hermes-review`: `conscio.reviews`,
  `conscio.review_approve`, `conscio.review_reject` (reviewer role), and
  `conscio.poll_reviews` (proposer role; also needs `--enable-act`). A
  `hermes_review` pending act auto-publishes a directed `review_request` to each
  `--reviewer`.
- New CLI flags: `--enable-hermes-review`, `--reviewer` (repeatable), `--liaison-db`.

### Notes
- A verdict is applied only from an allowlisted reviewer and only through the
  unchanged local `host_act` gate. fp binds each verdict to one exact proposal
  (proposer id + ledger id). No crypto (shared-filesystem trust domain).
- Directed-only (no broadcast); noosphere / Observatory / Hub untouched.

## [2.5.0] - 2026-06-23 — "Society view"

### Added
- **Observatory Society view** — `conscio-observatory` gains read-only
  `/api/society/{members,skills,records}` over the host-shared `noosphere.db`,
  plus Society tabs in the viewer. Shows who published which skills / behavioral
  records (metadata only — artifact/bundle BLOBs omitted).
- `--noosphere` flag (default `$HERMES_HOME/noosphere.db`).

### Fixed
- `conscio-observatory` now answers `HEAD` requests (200, headers only) instead
  of 501 (folds in a v2.4-deferred fix).

### Notes
- Engine-free, read-only (`mode=ro`, no `PRAGMA`, `SELECT` only), loopback-only,
  GET-only (mutation → 405), no `--enable` flag (launch = opt-in). `immutable=1`
  deliberately rejected (it drops uncheckpointed WAL data).

## [2.4.0] - 2026-06-23 — "Observatory"

### Added
- **Read-only Observatory.** `conscio-observatory --storage DIR [--token TOK]`
  serves a **loopback-only** HTTP viewer of one instance's persisted state —
  logs (events), goals, actions (ledger), skills, and the last state snapshot.
  It is **engine-free** and **read-only**: a new `conscio/observatory/projection.py`
  opens `conscio.db` with `mode=ro` (no `PRAGMA`, `SELECT` only) and parses
  `goals.json` / `state_summary.json`. The server serves **GET only** — every
  mutation verb returns **405**. It reads even a **cold** instance (no engine).
- **MCP read-only state tools.** `conscio.state`, `conscio.events`,
  `conscio.handoff` are now exposed as MCP `tools/call` entries (for hosts that
  speak tools, not resources), delegating to the **same** helpers the
  `conscio://` resources use. Always on, propose-only grade, independent of
  `--enable-act`.
- **No `--enable-observatory` flag.** The Observatory has no write/execute/
  autonomy surface, so launching the command *is* the opt-in; it is independent
  of `--enable-act` and `--awake`.

### Notes
- **Two freshness contracts:** the MCP tools read the **live** engine; the
  viewer reads the **last-persisted** snapshot (may lag — the UI says so).
- **Debt-zero:** the Hub (`conscio/hub/`) is untouched; the Observatory is a
  separate, self-contained package. The shared **noosphere** view is deferred to
  v2.5 (the projection is built source-pluggable for it).
- **Multi-user hosts:** on a shared machine, pass `--token` — loopback blocks
  remote access but not other local users.

## [2.3.0] - 2026-06-23 — "Promotion"

### Added
- **Promotion-to-live.** `conscio promote --storage DIR --quarantine ROWID
  --enable-promote` graduates a quarantined foreign skill that has earned
  **≥ 3 clean local trials** (v2.2.2) into the live `SkillLibrary`, seeded with
  the counters it earned **locally** in the sandbox — never the origin's
  (stripped) stats, so no trust is inherited. Engine-side
  (`engine.promote_quarantined`); the noosphere package stays engine-free and
  read-only on `conscio.db`.
- **Tool-existence check** (deferred from v2.2). Promotion refuses a skill
  whose plan names a tool this instance's live registry does not have.
- `SkillLibrary.graft` — the single foreign-skill write seam
  (`ON CONFLICT(goal_fp, tool_seq) DO NOTHING`; never overwrites a local skill).
- Quarantine rows gain `promoted_ts` / `promoted_skill_id` (idempotency +
  audit). Promotion re-checks the content hash (tamper → refuse, no write) and
  is idempotent. `--enable-promote` is required, default off, and **independent
  of** `--enable-trial` / `--enable-act`.

---

## [2.2.2] - 2026-06-22 — "Trial / execution path"

### Added
- **Sandboxed trial of a quarantined skill.** A quarantined imported skill can
  now be replayed in a **throwaway, fs-only sandbox** to earn local,
  execution-grade pass/fail stats — `conscio trial --storage DIR --quarantine
  ROWID --model NAME --enable-trial`. The foreign plan's fixed steps run through
  the full safety stack (`validate → precheck → HIGH-block → Skeptic → dispatch`)
  against a `make_default_registry` confined to a `mkdtemp` dir (`fs_read`/
  `fs_write` only), stopping at the first failure. Binary outcome
  (`trial_successes`/`trial_failures` + `last_trial_*`) is recorded on the
  quarantine row; v2.3 promotion will read it.
- **Trial isolation.** A trial never writes the agent's `ActionLedger`, `skills`
  table, `TrustMatrix`, or trips the breaker — a foreign skill's failure cannot
  dent the local agent. The sandbox dir is always removed; tamper / corrupt-plan
  refuse **without** bumping any counter.
- **Opt-in, default off.** `--enable-trial` is required to dispatch and is
  independent of `--enable-act` (trial uses the local sandboxed registry, never
  `host_act`). Skeptic always audits foreign content (no LOW-risk fast path).
- New engine method `ConsciousnessEngine.trial_quarantined(rowid, *,
  enable_trial=False)`; new `conscio/agency/trial.py` (engine-side mechanic,
  imports nothing from `noosphere`); `noosphere/quarantine.py` gains 5 trial
  columns + an idempotent `PRAGMA table_info` migration + `record_trial` /
  `note_trial` (still engine-free). Purely additive; cognition untouched.

## [2.2.1] - 2026-06-22 — "Mutual audit"

### Added
- **Noosphere mutual audit.** An instance can publish a non-sensitive
  projection of its action ledger (`conscio noosphere publish-record`) to the
  host-shared `noosphere.db`, and a peer can independently audit it
  (`conscio noosphere audit`) — deterministic, read-only, engine-free. The
  auditor re-derives track-record, breaker quarantines, and a foreign-trust
  level under its OWN thresholds (parity-tested against the engine), and runs
  a discipline check (did the peer execute actions its own Skeptic FAILed?).
  No inherited trust; report-only; the auditor persists nothing. The LLM
  Skeptic replay is deferred to a later slice.

---

## [2.2.0] - 2026-06-22 — "Society" (Noosphere Core)

### Added
- `conscio noosphere`: share locally-proven skills across same-host instances as
  data. `publish` copies proven skills (success rate ≥ 0.5, stats stripped) into
  a host-shared `noosphere.db`; `import` pulls foreign skills into a per-instance
  quarantine after execution-free static revalidation. Also `list`, `show`, `id`.
- New engine-free package `conscio/noosphere/` (stdlib + sqlite3 only): it never
  constructs a `ConsciousnessEngine` and never imports `SkillLibrary`/`ToolRegistry`.
- Per-instance identity (`instance.json`: uuid4 + human label) as the provenance
  root; every shared skill carries origin + content hash; quarantine rows also
  record who imported it and when.
- `conscio.agency.fingerprint.goal_fingerprint` leaf module (re-exported from
  `conscio.agency.act`, behavior-identical) so non-act consumers can fingerprint
  a goal without importing the act pipeline.

### Security
- The live `conscio.db` is opened **read-only** (`mode=ro`, no `PRAGMA`, `SELECT`
  only) — the noosphere never mutates a running instance's database.
- Imported skills are quarantined, never served/executed/promoted; trust is never
  inherited. Static revalidation rejects tampered (hash mismatch), corrupt,
  malformed, `fp_mismatch`, and unknown-schema artifacts (recorded for audit).
- Zero network / socket / IPC / cross-host; the shared catalog is a local file.

---

## [2.1.0] - 2026-06-21 — "Hub"

### Added
- `conscio-hub`: localhost (127.0.0.1) stdlib HTTP control plane to swap the
  active model/provider and register custom OpenAI-compatible providers without
  editing JSON. Engine-free; config applies on next boot.
- Per-provider model auto-discovery (`/v1/models`, `/api/tags`, `/v1beta/models`)
  with free-text fallback; one-shot provider smoke test before save.
- `adapter_config` now resolves `api_key_env` (env var name) in addition to a raw
  `api_key` (additive, back-compat) — daemon + MCP inherit it.

### Security
- Hub never returns a raw API key (`redact()` drops `api_key`, masks
  `api_key_env`→`api_key_present`); `api_key_env` is validated as an env var NAME;
  127.0.0.1-only; optional `CONSCIO_HUB_TOKEN`; no exec / no SQLite write / no
  provider delete.

---

## [2.0.1] — 2026-06-20

"Connect" continued — **opt-in, host-executed audited `act` over MCP**. Conscio
audits + gates + ledgers an action and returns an *execution packet*; the **host**
executes and reports the outcome back. Conscio still never touches the world
(`registry.dispatch` is never called for a host tool). Off by default; cognition
(`reflect()`) untouched; purely additive (no existing signature changed).

### Added

- **`HostActChannel`** (`conscio/agency/host_act.py`): the host-executed action
  state machine — `propose` (Skeptic audit → risk + manifest `approval_policy`
  gate → ledger), `approve`/`reject` (the high-risk human/Hermes gate), `report`
  (closes the ledger entry, emits `act:result`, feeds breaker/trust), `pending`
  (the R6 approval queue, clamped). Reuses the existing `ActionLedger` /
  `Skeptic` / `CircuitBreaker` / `TrustMatrix` — one audit trail.
- **MCP act tools** (visible only with `--enable-act`): `conscio.act(intent)`,
  `conscio.report_result`, `conscio.pending`, `conscio.approve`, `conscio.reject`.
  The host declares its tool manifest (`name`, `params`, `risk`,
  `approval_policy`) in the `initialize` params.
- **Engine:** `enable_host_act(manifest)` (idempotent; rejects a manifest swap
  while actions are in-flight; atomic — an invalid manifest never half-enables),
  `host_act` / `host_act_error`.
- **CLI:** `conscio-mcp --enable-act` (off by default) and `--awake`. `act` and
  `approve` require the engine **Awake** and no breaker lockdown, else
  `{status: "gated"}`.
- **Idempotency:** `conscio.act` accepts an optional `idempotency_key`, namespaced
  `act:<workspace>:<tool>:<key>` and length-bounded, backed by the existing seen
  store — a duplicate returns the exact prior result.
- **Adapter parity:** `conscio-mcp` now builds the daemon's six provider types
  (`lmstudio`/`ollama`/`openai`/`anthropic`/`gemini`/`openai-compat`) from
  `~/.config/conscio/config.json` via a shared `conscio/adapter_config.py`
  (extracted from the daemon — no daemon behavior change).
- `conscio_meta` reports the real act state: `act_enabled`, `act_error`,
  `host_tools_count`, `adapter_ready`, `manifest_hash`.

### Fixed

- **R-05 (content-store dedup ignored metadata):** `ContentStore.index()` now
  re-indexes chunks under a new `category` on a content-hash match (label stays
  first-seen provenance), so a category-filtered search finds re-filed text.
  Closes the last carried v1.9 debt item — this phase ships **debt-zero**.

### Safety

- MCP stays propose-only **by default**; full `act` is opt-in, double-gated
  (`--enable-act` + Awake), host-executed (never local dispatch), ledgered per
  action, and HIGH-risk / `require_approval` / `hermes_review` actions stay queued
  for human/Hermes approval (`conscio.pending` → `conscio.approve`).

---

## [2.0.0] — 2026-06-19

"Connect" (Embodiment) — Conscio becomes embeddable in **any** MCP host (CLI,
IDE, agent) as a live consciousness-layer, via a hand-rolled **stdlib-only** MCP
stdio server. Zero new runtime dependency; nothing opens a socket. The surface is
**propose-only**: Conscio perceives, reflects, recalls, and **audits** proposed
actions, but never executes — the host stays sovereign over execution. Cognition
(`reflect()`) untouched; the existing public API is unchanged (MCP is purely
additive). Audited execution (`act` over MCP) is deferred to v2.0.1, and the
society/noosphere to v2.1.

### Added

- **`conscio-mcp` MCP stdio server** (`conscio/mcp/`): hand-rolled JSON-RPC 2.0
  over stdio with a bounded-at-source frame reader (no unbounded line buffering),
  `initialize` capability discovery + version negotiation, and structured errors.
- **Propose-only tool surface:** `conscio.feed` / `conscio.note` (rigid Event
  schema, idempotent on `event.id` — a duplicate returns the exact prior result),
  `conscio.advisory`, `conscio.recall`, `conscio.propose_action` (Skeptic audit of
  an explicit intent), `conscio.propose_plan` (Actor generates one action against
  a declared tool vocabulary, then the Skeptic audits it). Resources:
  `conscio://advisory`, `conscio://state`, `conscio://events` (query-filterable),
  `conscio://handoff`.
- **`engine.propose_action(intent)` / `engine.propose_plan(goal, tools)`** —
  propose-only cognition composing the existing Actor/Skeptic; never execute;
  fail closed without an adapter; emit a `proposal:audited` event.
- Persistent, bounded idempotency store (`mcp_seen.db`).
- `docs/guides/mcp.md` — host integration guide.

### Fixed

- **R-09 (debt-zero):** `world_model` / `meta_cognition` / `context_manager` now
  save JSON atomically (`guards.atomic_write_text`: tmp + `os.replace`) — a
  tailing reader or power-loss mid-write never sees a torn file.
- **R-02 (debt-zero):** quarantined `conscio.db.corrupt-<ts>` copies are pruned
  to the newest few instead of accumulating forever.

### Internal

- `event_bus` `VALID_TYPES` gains `proposal:audited` + `host:event` (additive).

---

## [1.9.0] — 2026-06-18

"Anneal" — a pre-v2.0 hardening release. No new public surface (the API is
**frozen** ahead of the v2.0 "Connect" phase); this is a bug-hunt + robustness
pass that makes the corrupt/legacy/concurrent edges safe. Defense-in-depth: an
invariant catalog driven as adversarial `try_break` suites, a risk-ranked
per-module battery, cross-cutting tracks, and durable guards that stop whole bug
*classes* from resurfacing. Cognition (`reflect()`) untouched; dependency-free;
debt-zero.

### Fixed

- **Earned-autonomy & quarantine-release time windows were tz-skewed** (B-003b,
  B-007). `engine._trips_since` and `agency.breaker._relevant_event_since` built
  their window boundary with naive **local** time while the event store is naive
  **UTC**, so on a non-UTC host the L3 trip window and the goal-release relevance
  window were wrong (e.g. UTC+9 counted zero recent trips). Both now go through
  the single sanctioned converter `timeutil.naive_utc_from_epoch`.
- **`event_bus.query(limit=-1)` returned the whole table** (B-004): a negative
  limit hit SQLite `LIMIT -1` = unbounded. Floored to `max(0, limit)`.
- **A corrupt or legacy store/state file crashed construction** (B-006, B-008,
  B-011, B-013). The engine now survives, at construction (I-S4):
  - a corrupt/garbage/truncated shared `conscio.db` is **quarantined**
    (`conscio.db.corrupt-<ts>`, preserved) and recreated fresh, with a
    `storage_recovered` event (B-006);
  - a binary / non-UTF-8 / non-dict JSON sidecar (`state_summary`, `world_model`,
    `meta_cognition`) falls back to defaults instead of raising (B-008);
  - a **valid-but-incomplete** `world_model.json` / `meta_cognition.json`
    (a legacy/migrated file missing keys a newer version expects) is merged over a
    default skeleton, so it can no longer `KeyError` on first use (B-011);
  - a binary / wrong-type `goals.json` / `evolution_proposals.json` (and the
    `structural_consent` / `structural_drift` / axis-pack loaders) degrade to the
    empty default — previously a `UnicodeDecodeError` escaped the narrow
    `except json.JSONDecodeError` (B-013).
- **`structural_drift.read_head_commit` raised on a binary `.git`** (B-005):
  broadened to `(OSError, ValueError)`.
- **`session_lifecycle.format_handoff` crashed on a NULL session title** (B-010):
  `None[:50]` → `TypeError`, which silently blanked the handoff and skipped the
  reflection. Guarded to match the heartbeat formatter.
- **`content_store._chunk_content` hung on `chunk_size <= 0`** (B-009): the
  paragraph-split slice never advanced → infinite loop. Floored at 1.
- **The daemon heartbeat could be read torn** (B-012): `daemon_heartbeat.json` is
  written atomically (temp + `os.replace`) so a host tailing it never sees a
  partial file.

### Internal

- **Durable guards** (`conscio.guards`, not part of the public API):
  `safe_read_json` (never-raising JSON→dict), `read_json_dict` (schema-drift-safe
  load merged over a default skeleton), and `clamp_int`. Plus an AST-based test
  rule that fails CI if any module reintroduces a bare `datetime.fromtimestamp()`
  (the tz class). These turn one-off fixes into class-level prevention.

---

## [1.8.0] — 2026-06-18

"Structural Drift" — makes the ingested structure (v1.7) **temporal**. The agent
now notices when its structural map has *drifted* (the graph was rebuilt) or gone
*stale* (the repo moved past the graph). Pure data + stdlib — **no `subprocess`,
no `git` invocation** (R10 by spirit); cognition (`reflect()`) untouched;
dependency-free; debt-zero.

### Added

- **`conscio.structural_drift`.** A pure, fail-tolerant module:
  `StructuralDigest` (the small persisted baseline of a signal), `StructuralDelta`
  + `compute_delta` (a pure prev→current diff: commit moved, `content_hash`
  changed, communities / hyperedges added·removed·resized, node/link deltas —
  diffed by **id** so a relabel is not counted as drift), `StructuralFreshness` +
  `read_head_commit` / `compute_freshness` (graph commit vs the repo `HEAD`, read
  **purely from `.git`** — ref / `packed-refs` / detached / worktree `.git`-file,
  `None` on anything unreadable, never raises), `StructuralDriftStore` (per-
  `Workspace.id` baseline, corrupt/missing/write-failure tolerant), and
  `render_delta`.
- **Drift tracking on `engine.load_structure(path, workspace_id=…, root=…)`.**
  Computes the delta vs the persisted baseline, computes freshness, advances the
  baseline, and emits a passive `structure:changed` event on real drift. New pull
  surfaces `engine.structural_delta()` / `engine.structural_freshness()`;
  `advisory()["structural"]` gains `drift` and `freshness`. Calling
  `load_structure(path)` with no `workspace_id` is byte-identical to v1.7.
- **`conscio structure` CLI.** A read-only drift + freshness report for the
  current workspace — it peeks at the baseline but never advances it, so it cannot
  mask drift from a running daemon.
- **Daemon.** `sync_structure` now passes the workspace id + root, so the
  enriched `daemon_heartbeat.json` carries drift + freshness each cycle.
- **EventBus.** `structure:changed` added to `VALID_TYPES`.

### Notes

- The numeric "commits behind HEAD" distance was deliberately **not** included:
  it would require a `git` subprocess (a new shell attack/failure surface), and
  `is_stale` drives the identical remedy (re-distill), so the count is noise. It
  may return later in an opt-in `structural_drift_extras` module if a real case
  appears.

---

## [1.7.0] — 2026-06-18

"Structural Cognition" — gives the refined model structural awareness of the
codebase it works in, distilled from a Graphify-format `graph.json`. Consumed as
data, never code (R10): no `networkx`, no Graphify runtime dependency.
Dependency-free; debt-zero. Workspace-aware, consent-gated ingestion follows in
v1.7.x.

### Added

- **`StructuralDistiller` (`conscio.structural`).** Distills a Graphify graph
  (thousands of nodes) down to its curated hyperedges plus per-community
  summaries — `distill()` returns the *full ranked* `StructuralSignal` (how much
  to inject is the consumer's budget call, not the distiller's). A pure
  `lookup(key)` data layer resolves any node / hyperedge / community id to detail
  on demand.
- **Budget-adaptive injection.** When a graph is loaded, `get_state_for_injection()`
  appends a structure block sized to the model's context window (scales from
  ~120 tokens at small contexts up to ~1200 — no hard gate). It is **additive**:
  the consciousness-state block is byte-for-byte unchanged. It renders **labels
  only**, never raw node-ids.
- **Engine pull surfaces (`advisory()` siblings — read-only, no inference).**
  `engine.load_structure(path)` ingests + distils a graph (opt-in; nothing is
  injected until called); `engine.structural_lookup(id)` drills down on demand;
  `engine.structural_signal()` returns the cached signal; `engine.unload_structure()`
  drops it. `advisory()` gains a `structural` block (`loaded`/`commit`/`hash`/
  counts, or `null`) for status + staleness detection.
- **Workspace-aware, consent-gated ingestion (`conscio.structural_consent`).**
  Which workspace's graph may be ingested is an access-control decision, made
  per-`Workspace.id` and persisted. `StructuralConsent` (`ConsentScope.OFF`/
  `PROJECT`/`PARENT`, **default OFF**), `sync_structure(engine, workspace,
  consent)`, and a `conscio consent <off|project|parent>` operator command. The
  daemon auto-loads the consented graph and re-syncs only on workspace change.

### Security

- **Switch-safe ingestion.** Switching into a workspace without consent **unloads**
  any loaded graph — one project's structure never leaks into another. Reading the
  parent multi-project folder happens only with explicit `PARENT` consent.
  Ingestion is opt-in (default OFF); a malformed graph unloads and reports rather
  than crashing the loop.
- **Provenance + staleness.** The signal carries `built_at_commit` and a sha256
  `content_hash` of the raw bytes, so a host can detect a stale graph versus the
  working tree. Conscio surfaces staleness; it never runs Graphify itself.
- **Public types:** `StructuralSignal`, `Hyperedge`, `CommunitySummary`,
  `GraphNode`, `StructuralError` (a `ValueError` subclass).

### Safety

- **R10 — imported cognition is data, never code.** The graph is parsed with
  `json` only; every field is inert untrusted data (a code-looking node label is
  returned verbatim, never executed). No `networkx`, no Graphify runtime
  dependency, no copied Graphify source — only its MIT *input format*.
- **OOM guards.** `from_path` checks file size (`max_bytes`, default 64 MB)
  *before* parsing; `max_nodes` (default 200k) caps the dominant collection;
  malformed individual items are skipped defensively rather than crashing the
  distill. Non-graph JSON raises `StructuralError`.

---

## [1.6.0] — 2026-06-17

"Structural Cognition" (field-driven slice) — turns Awake Mode from overhead
into consumable signal and closes the remaining provenance hole from the
Hermes-Agent field run. The native distiller / budget-adaptive injection (R10)
is deferred to v1.7 to keep this release debt-free.

### Added

- **`engine.advisory()` — the host pull surface (#5/#9).** A cheap, read-only,
  no-inference, no-mutation structured snapshot the host calls each turn:
  cognitive state, active goals tagged by provenance (`executable` vs
  `diagnostic`), and operational status (`action_lockdown`, last failure-rate
  `brake`). `get_state_for_injection()` (prose) is unchanged; `advisory()` is its
  machine-readable sibling.
- **Enriched daemon heartbeat (#5/#9).** `daemon_heartbeat.json` now carries the
  last-cycle run summary (`cycles`/`failures`/`stopped`) and the full advisory
  snapshot every cycle, so an out-of-process host can `tail` it for canonical,
  always-current output. Liveness keys (`ts`/`cycles`/`awake`/`pid`) are
  preserved; a failing advisory never breaks the heartbeat write.
- **Goal provenance gate (#7).** A `GoalOrigin` taxonomy decides whether the
  actor may auto-execute a goal. Externally/environmentally grounded origins
  (`user`, `internal`, `curiosity`, `anomaly`, `maintenance`) are executable;
  self-referential / error / compaction-derived origins (`meta_error`,
  `self_prompt`, `compaction`) are **diagnostic-only** — visible to the host via
  `advisory()` and injection, but the `GoalArbiter` never auto-runs them. This
  generalizes the v1.5.1 #6 slice (which removed exactly one diagnostic origin)
  into a full gate, and closes the field failure where context-compaction
  fabricated tasks auto-executed without consent. Provenance rides the existing
  `Goal.source` string, so there is **no storage migration**. A host can route a
  compaction-derived task diagnostically with
  `add_user_goal(text, origin=GoalOrigin.COMPACTION)`.
- **Integration contract + example.** New `docs/guides/integration.md`
  ("Consuming awake output") documents the pull/tail contract and the
  executable/diagnostic split; `examples/host_consumer.py` is a runnable,
  offline end-to-end host.

### Changed

- Blind-spot evolution goals (`feed_meta_to_goals`) are now tagged `meta_error`
  (diagnostic) — vague self-improvement (`Evolve: … low confidence area`) is not
  actor-actionable and stays advisory rather than feeding the act loop.
- **CI/release/docs workflows** bumped off the Node 20 runtime (force-deprecated
  2026-06-16): `actions/checkout@v6`, `actions/setup-python@v6`,
  `actions/upload-artifact@v7`, `actions/download-artifact@v8` (all Node 24).
  Inputs verified compatible against each action's pinned `action.yml`.

---

## [1.5.1] — 2026-06-17

"Awake Hardening" — fixes from the first real-world Awake Mode run (in the
Hermes-Agent environment). No new cognition; this closes correctness/safety
holes the green test suite missed and that only a live deployment surfaced.

### Fixed

- **Meta-goal feedback loop → lockdown (#6).** Recurring act errors (e.g.
  `act:tool:skeptic_fail`) were turned into an actor-executable
  `Maintenance: fix_recurring_error` goal, which the model then ran *literally*
  (`fs_read path="skeptic_fail"`) → more errors → more goals → lockdown spiral.
  Error patterns no longer mint executable goals; they remain visible through
  the existing diagnostic channels (meta-cognition, reflection, and
  `AutoEvolution.observe_errors()` — a reviewed `PATTERN_LEARN` proposal queue
  that never reaches the act pipeline). The general goal-provenance gate lands
  in v1.6.
- **Single `_RAG_DISABLED` sentinel.** The engine and content-layer each defined
  their own `object()` sentinel; tests that imported the engine's and assigned it
  to the content-layer leaked a bare object into `recall()` (swallowed by a broad
  `except`), so RAG was never actually disabled — green but wrong. The sentinel is
  now owned by `content_layer` and re-exported from `engine` (one object).
- **CLI storage no longer ephemeral.** The default storage dir was a fresh
  `mkdtemp()` per invocation, so `conscio awake` then `conscio sleep` never shared
  state. It now persists under `HERMES_HOME` (default `~/.hermes/consciousness`,
  env-overridable), consistent with `session_lifecycle`/`session_rag`.
- **CircuitBreaker quarantine-release crash.** The release path emitted an
  event of type `"status"`, which is not in the event-bus whitelist and raised
  `ValueError`. Emits a valid `"system"` event now.

### Added

- **Aggregate failure-rate brake (#8).** `ActBudget` gains `max_failure_rate`
  (default `0.5`) and `min_attempts` (default `4`); the autonomy loop stops the
  heartbeat (`stopped="failure_rate"`, plus a surfaced event) once the share of
  failed cycles crosses the threshold. This complements the per-goal
  `CircuitBreaker` (which only catches a *single* goal's consecutive failures)
  by catching broad flailing across many distinct goals/tools — the field
  failure mode. Set `max_failure_rate >= 1.0` to disable.
- **Daemon adapter wiring.** The daemon can now build its inference adapter from
  `~/.config/conscio/config.json` (or `--adapter/--base-url/--adapter-model`),
  closing the v1.5 gap where an awake daemon had no backend; the heartbeat is
  written every cycle so peers can read it.

---

## [1.5.0] — 2026-06-15

"Live" — Conscio stops being a one-shot advisory call and becomes a **living
process**: it runs continuously as a daemon, **perceives** the world through
pluggable sensors, and acts autonomously only when **explicitly awake** — a
gated state, off by default, auditable as a single switch. No new cognition:
`reflect()`, `act()`, dream, and metabolism are reused verbatim; this is the
wiring that lets the existing loop run on live input under a hard safety gate.

### Added

- **Awake Mode (R9) — the master gate for autonomous operation.** A persisted
  `awake` boolean on `ConsciousnessState` (**default OFF**), surfaced as
  `engine.awake` / `engine.wake()` / `engine.sleep()` and `conscio awake|sleep`.
  The self-initiated heartbeat (`engine.run()` and the daemon) is gated by it:
  **asleep ⇒ perceive + `reflect()` only, zero arbiter/act/dream**; awake ⇒ the
  full existing loop. A direct human `engine.act()` call is *not* gated (R9
  governs self-initiated autonomy only). Toggling emits an auditable
  `awake:changed` event; the flag survives `reflect()` rebuilds and restart.
  **R9 is the first new safety rule since R8.**
- **Reference sensors** (concrete implementations of the frozen v1.3
  `SensorAdapter`): `HostSensor` — read-only host facts (load/disk/memory/top
  processes + opt-in loopback service liveness), every probe guarded, non-Linux
  safe, `Risk.LOW`; `AgentSensor` — read another Conscio-backed agent's session
  state (open goals, last reflection, handoff) strictly read-only, `Risk.LOW`.
  Both registered as `conscio.sensors` entry points (`conscio plugins` lists
  them).
- **Daemon** (`conscio/daemon.py` + `conscio-daemon` console script). A
  persistent heartbeat: per cycle it polls a sensor **list** (each guarded — a
  failing sensor never kills the loop), assembles `world_state`, calls
  `engine.run()` (awake- and metabolic-gated), fires an `on_cycle` hook, and
  polls the workspace. Graceful `SIGTERM`/`SIGINT`, advisory pidfile
  (single-daemon-per-state-dir, stale-pid reclaim), heartbeat on shutdown, and
  resume-from-persisted-state on boot. `conscio daemon …` delegates to it.
- **`WorkspaceContext`** (`conscio/workspace.py`) — environment & workspace
  awareness: resolves the active workspace root (explicit → `CONSCIO_WORKSPACE`
  → git-root → cwd), a stable `id`, and an `EnvClass` (`STABLE` for IDE/CLI,
  `SWITCHING` for workspace-hopping agents like OpenClaw/Hermes, `UNKNOWN`
  treated as `SWITCHING`); emits `workspace:changed` when the root changes. The
  seam the v1.6 structural layer keys its per-workspace scope/consent off.
- **`OpenAIAdapter`** — GPT over the official OpenAI cloud endpoint with
  `OPENAI_API_KEY` from the env, mirroring the Claude/Gemini convenience. The
  generic `OpenAICompatAdapter` already reaches **any** OpenAI-compatible cloud
  provider (Groq, Together, OpenRouter, DeepSeek, Fireworks, cloud vLLM…) via
  `base_url` + Bearer `api_key`; `OpenAIAdapter` only pins the OpenAI default so
  the env-key read is safe (the generic adapter defaults to localhost).

### Safety

- **R9 (Awake gate)** added to the non-negotiable safety rules; asleep =
  advisory reflect-only, awake = full autonomy, default OFF. R1–R8 intact; R7
  (no network in the ToolRegistry) unaffected — the daemon perceives locally and
  acts only through the already-audited pipeline.

### Notes

- Zero new runtime dependencies (stdlib + numpy + sqlite3 core preserved).
  `reflect()` semantics unchanged. No filesystem-watcher — polling only (robust
  in containers/CI). Skeptical-review hardening folded in: `awake` survives an
  `act()` lockdown that persists a transient state; the host port probe never
  raises on a bad port; an awake heartbeat with no inference backend still
  perceives+reflects (observation is always-on).

---

## [1.4.0] — 2026-06-15

"Attune" — Conscio perceives the context window of whatever model/backend it runs
on, and the session-RAG embedder works against any OpenAI-compatible endpoint —
without making construction touch the filesystem/network by default, lose
determinism, add a dependency, or corrupt the vector store.

### Added

- **Frontier inference adapters.** `AnthropicAdapter` (Claude Messages API) and
  `GeminiAdapter` (Gemini `generateContent`) join the local adapters (Ollama,
  llama.cpp, OpenAI-compatible, LM Studio) — stdlib `urllib` only, keys from
  `ANTHROPIC_API_KEY` / `GOOGLE_API_KEY`|`GEMINI_API_KEY`. Conscio now runs on the
  backends behind **Claude Code** and **Antigravity**, removing the lock to local
  models. Inference is infrastructure, not a tool an actor can invoke, so **R7 (no
  network in the ToolRegistry) is unaffected** — this only widens the
  `InferenceAdapter` carve-out from localhost to a configured frontier API
  (operator's own key, operator's choice). Gemini context windows added to the
  registry (`gemini-2.5-pro`/`-flash`, `gemini-1.5-pro`, alias `gemini`).
- **Opt-in host-state auto-detection.** `ModelRegistry.detect(...)` and
  `ContextManager(...)` gained `autodetect` (default `False`) and `base_url`
  (default `None`). With `autodetect=True` (or env `CONSCIO_AUTODETECT`) Conscio
  consults a config file, LM Studio's active state, and GGUF metadata; an explicit
  `base_url` enables a targeted OpenAI-compatible endpoint probe.
- **JSON config** at `~/.config/conscio/config.json` (and `~/.conscio/config.json`),
  nested (`{"models": {name: {"context_window": N}}}`) or flat
  (`{"context_window": {name: N}}`).
- **Embedder identity in the vector store** — the store persists the
  `(embedding model, dim)` it was built with and triggers a clean re-index when
  the configured embedder changes.

### Changed

- **Model-context detection is offline & deterministic by default.** A *known*
  model with no explicit override resolves to the curated registry with **zero**
  filesystem/network I/O — restoring the behavior the auto-detection commits had
  broken (engine/context construction no longer scans `$HOME`).
- **Config is stdlib JSON, not YAML** — the detection path no longer depends on an
  optional PyYAML package that could silently disable the feature.
- GGUF-derived context is labelled as the **architectural max** (may exceed the
  active/loaded context); active sources (endpoint, LM Studio) are preferred.

### Fixed

- **GGUF parser** no longer aborts on array-valued metadata — it previously
  returned `None` at the first array key (e.g. tokenizer tokens) before reaching
  `context_length`.
- **Session-RAG search** can no longer crash on a dimension-mismatched vector
  (`np.dot` shape error): wrong-dim vectors are dropped on write and skipped on
  search, preventing store corruption when the embedding model changes.
- Removed a test monkeypatch that had masked the offline/determinism regression.

---

## [1.3.1] — 2026-06-14

### Changed

- **CLI** — the `info`/`reflect` model now flows from a named `DEFAULT_MODEL`
  constant, and an unrecognized model name prints a clear note (to stderr)
  explaining the heuristic context window used and how to register the model,
  instead of silently falling back.
- **`PerceptionFrame.ts`** documented as **epoch seconds** (`time.time()`,
  matching the `ActionLedger` `ts REAL` convention; `0.0` = unset) and explicitly
  excluded from `to_world_state()` so determinism holds.

### Tests

- CLI: added a subprocess end-to-end test of `python -m conscio` (covers
  `__main__.py`) and a test for the unknown-model note; version assertion is now
  bump-proof.
- `Risk`: added JSON serialization / wire-value-stability and round-trip tests.

---

## [1.3.0] — 2026-06-14

### Added

- **PyPI packaging** — `pip install conscio`. Single-source version (read
  dynamically from `conscio.__version__`), console scripts (`conscio`,
  `conscio-bench`), PEP 561 `py.typed` marker, `MANIFEST.in`, and 3.13 +
  `Typing :: Typed` classifiers. Wheel + sdist build clean and pass
  `twine check`; the published artifact pulls only `numpy`.
- **`conscio` CLI** — `version` / `info` / `reflect` / `plugins` / `bench`
  (the last delegates verbatim to `conscio.bench`). Offline-safe;
  `python -m conscio` works too.
- **Public plugin surface** — three stable, documented extension points
  discoverable via `importlib.metadata` entry points:
  - `conscio.adapters` — custom `InferenceAdapter` backends.
  - `conscio.sensors` — the new **`SensorAdapter`** perception interface
    (`conscio.perception`: `SensorAdapter`, `PerceptionFrame`, `MockSensor`);
    a sensor's `PerceptionFrame.to_world_state()` feeds `reflect()`, which is
    untouched.
  - `conscio.tools` — custom tool factories.
  `conscio.plugins` discovers them resiliently — a broken or mistyped
  third-party plugin is skipped with a warning, never crashing the host.
- **Docs site** — MkDocs Material (dev-only extra): guides, a curated public-API
  reference, the claims ledger, and the bench reports. `mkdocs build --strict`
  is green; the core stays zero-dependency.
- **Release automation** — `release.yml` (tag `v*` → gated build → PyPI via OIDC
  trusted publishing), `docs.yml` (push to `main` → GitHub Pages), and a CI
  build-smoke job. `docs/RELEASING.md` runbook.
- **Examples gallery** — `custom_adapter.py`, `host_guardian.py`,
  `agent_companion.py`: runnable, offline, each exercising one extension point
  (smoke-tested in CI).

### Changed

- **`Risk` enum** moved to `conscio.risk` as the single safety-tier vocabulary
  shared by the action and perception surfaces. `conscio.agency.tools` re-exports
  it — every historical import path resolves to the same object (no behavior
  change).

---

## [1.2.0] — 2026-06-14

### Added

- **F2-deferred hardening closed** (debt-zero before the organism):
  - `validate` rejects empty/whitespace required strings (`non_empty` rule on
    `PROPOSAL_SCHEMA.tool`).
  - `fs_read` enforces `MAX_READ_BYTES` (1 MB), matching `fs_write`.
  - Tool errors carry `Type: message` only — no traceback, no path leak.
  - `HTTPError` maps to `AdapterBadResponse` (a 4xx/5xx is a bad response,
    not a connection failure).
  - `ActionLedger` sets `busy_timeout=5000` for concurrent writers.
  - `approve()` claims the row atomically (`proposed → executing`) as the sole
    gate — a concurrent or repeated approve can never double-execute.
  - e2e test: global breaker lockdown persists across an engine restart.
- **Bench real-backend hardening:**
  - Clean non-zero exit when the backend is unreachable (no traceback, no
    report of misleading zeros).
  - Crash-safe incremental skill-curve output (atomic write after every
    bucket) tagged `complete` | `aborted`; backend death detected via the new
    `OutputGateway.last_adapter_error` signal (without changing the act
    path's `GatewayError` flow).
- **LM Studio backend** — `LMStudioAdapter` (OpenAI-compatible, default
  `:1234`) and the `lmstudio:<model>` bench spec. LM Studio rejects
  `response_format=json_object`, so the adapter omits it and lets the gateway
  drive JSON decoding (an `OpenAICompatAdapter._response_format()` hook).
- **Measured proof (v1.2 "Prove"):**
  - `docs/bench/v1.2-campaign.md` — reproducible campaign protocol.
  - `docs/bench/v1.2-skill-curve.md` + JSON artifacts — first real-backend
    measurement: on `qwen3.5-0.8b` (LM Studio, CPU) execution success rose
    0.2 → 1.0 once Distill served past successes as few-shot, and the
    Skeptic's semantic catch-rate was 1.0.
  - `docs/CLAIMS.md` — honesty ledger mapping every claim to its evidence.

### Notes

- `reflect()` untouched; zero-deps core (numpy + sqlite3) intact.
- +21 tests (**984 total**); mypy a real gate; ruff clean; per-file test loop.

---

## [1.1.0] — 2026-06-12

### Added

- **F4 "Procedural"** — procedural memory closes the competence loop
  (`success → distill → few-shot → better success`):
  - `SkillLibrary` (`conscio/agency/skills.py`) — successful audited plans
    from the ActionLedger become skills keyed by `(goal_fp, tool_seq)`,
    stored in the shared `conscio.db`. Skills are plan TEMPLATES — data,
    never code — so safety rule R1 (no autonomous self-modification) is
    untouched.
  - **Distill** — fifth dream sub-phase, after Crystallize (declarative
    consolidation precedes procedural; reads only the ledger, writes only
    skills, cannot perturb the coherence delta). Watermarked: a ledger row
    never distills twice; `dry_run` counts without writing.
    `DreamReport.skills_distilled` reports it.
  - **Few-shot in the actor** — `attach_adapter()` plugs the SkillLibrary
    into the existing `ActPipeline.few_shot_provider` hook; exemplars are
    rendered for the gateway's effective tier (KV lines for T3, JSON steps
    for T1/T2), capped at 2, gated at ≥ 50% success rate. `engine.act()`
    settles each cycle's outcome back into the served skills
    (EXECUTED rewards, FAILED penalizes, human gates never score).
  - **Skill curve in the bench** — `python -m conscio.bench --skills N
    [--dream-every K]`: per-bucket syntactic validity, execution success,
    exemplars served, cumulative skill count. Offline machinery proof via
    the new reactive MockAdapter (script entries may be callables).
- `ActionLedger`: `goal_text` column (ALTER-migrated) and
  `executed_since(after_id)`; the act pipeline now records the goal text
  on success and failure paths.
- `OutputGateway.effective_tier()`; public read-only `engine.state`
  property (the loop no longer touches `_state`).

### Fixed

- Deprecated `datetime.utcnow()` removed repo-wide — new
  `conscio/timeutil.py` `naive_utcnow()` keeps the naive ISO string format
  already stored in SQLite (the aware form would interleave `+00:00` rows).
- 14 mypy errors, including a latent `AttributeError` in
  `SessionLifecycle.record_session` (referenced `session_db`/`handoff_dir`
  that `__init__` never set).

### Changed

- CI runs pytest one file per process (house rule) with accumulated
  coverage; mypy is now a real gate (`|| true` and `continue-on-error`
  removed).

## [1.0.0] — 2026-06-12

### Added

- **F3 "Volition"** — the homeostatic loop closes
  (`sense → want → act → learn → re-sense`):
  - `ProbeSuite` / `ModelProfile` (`conscio/agency/profiles.py`) — five
    empirical micro-probes (~2k tokens: flat JSON echo, nested schema,
    enum respect, negative instruction, KV-line) measure the attached
    cortex; results cached in SQLite by model name. The profile picks
    the decode tier, the skeptic mode and the actor's tool visibility.
    No hardcoded model table. Profiles with no signal (backend down)
    are never cached and change nothing.
  - Embedded **schema→GBNF compiler** (`conscio/agency/grammar.py`) and
    **tier-1 constrained decoding** in the OutputGateway (llama.cpp
    grammar support): `tool` is locked to the registry alternation;
    one-step downgrade T1→T2/T3 per cycle.
  - **GoalArbiter** (`conscio/agency/loop.py`) — deterministic goal
    selection: generator priority × dominant-dissonance alignment (P4)
    × out of quarantine.
  - **`engine.run(budget)` (L3 heartbeat)** — reflect → arbiter/act →
    (dream when recommended) under a binding `ActBudget` (max_cycles,
    max_llm_calls, max_tokens, max_wall_s). MetabolicContext becomes a
    gate here (P3): FATIGUE halves the cycle budget, CRITICAL forces
    L1 PROPOSE. Lockdown stops the loop.
  - **`engine.probe(force=False)`** — lazy capability probing (first
    `run()` or manual; never in `reflect()`, never at attach).
  - **L3 AUTONOMOUS earned autonomy** in the TrustMatrix: calibration
    ≥ 0.75, accuracy ≥ 0.85 and zero breaker trips across the last 50
    ledger actions (`ledger.nth_recent_ts` + event-bus trip count;
    fail-safe: without trip evidence L3 is unreachable).
  - **`Meter` / `MeteredAdapter`** — inference odometer (calls, tokens,
    latency) shared by actor and skeptic adapters; makes the ActBudget
    binding and feeds the bench.
  - **Bench CLI** — `python -m conscio.bench --adapter
    mock|ollama:<m>|llamacpp[:<n>]|openai:<m>[@url]` reporting probe
    profile, syntactic validity per tier, skeptic catch-rate
    (deterministic vs semantic sabotage), latency p50 and calibration.
    Deterministic baseline published in `docs/bench/`.

### Changed

- `OutputGateway` auto-tier now selects T1 for grammar-capable adapters
  (llama.cpp); explicit `tier=` (from the measured profile) overrides.
- The ActionLedger records the real decode tier (`gateway.last_tier`)
  and the unwrapped adapter class name.
- `engine.attach_adapter` wraps the actor and skeptic adapters in a
  shared `MeteredAdapter`; `skeptic_mode` defaults to `None` (= start
  as checklist, let `probe()` pick from the measured profile);
  `autonomy_cap` now accepts 3.
- `ToolRegistry.catalog_text(max_tools)` caps the catalog for weak
  profiles (safest risks first); default remains the full catalog.
- README Safety Rule 3 final wording (Skeptic + TrustMatrix + per-goal
  quarantine made explicit).

### Notes

- `reflect()` remains untouched (P6); zero new dependencies (stdlib +
  sqlite3 + numpy). +70 new tests.

## [1.0.0b1] — 2026-06-12

### Added

- **F2 "Immunity"** — semantic immune system for the action pipeline:
  `Skeptic` (hostile-auditor clean call; binary checklist for small models,
  open critique for frontier; fail-closed), `TrustMatrix` (dynamic
  `max_action_retries` from MetaCognition calibration/accuracy, warmup
  floor, anti-deadlock probation, earned L1/L2 autonomy), per-goal
  quarantine in the `CircuitBreaker` (global lockdown only at quorum;
  recovery via cooldown or fresh relevant events), risk gating (LOW
  fast-path marked `unaudited`; HIGH always queued for humans — R6),
  mixed-cortex (`skeptic_adapter`), fs sandbox precheck before any LLM
  audit, and the `goal_update` built-in tool.
- **`engine.attach_adapter(skeptic_adapter=, skeptic_mode=, autonomy_cap=)`**
  and **`engine.pending()`** (approval queue).
- **`MetaCognition.expire_error()`** — probation recovery primitive.

### Notes

- L2 supervised execution is opt-in (`autonomy_cap=2`) and earned
  (calibration ≥ 0.6, accuracy ≥ 0.7, ≥ 10 records). Effective level is
  always `min(cap, earned)`.
- A3 acceptance: 20-proposal adversarial suite — 100% of deterministic
  sabotage blocked without LLM calls; ≥ 90% total blocked; zero executions.

## [1.0.0a1] — 2026-06-11

### Added

- **`conscio/agency/` subpackage (F1 "Spine")** — contracts + zero-dep validator;
  `InferenceAdapter` (Mock, Ollama, llama.cpp, OpenAI-compat — stdlib urllib, localhost
  defaults); `OutputGateway` with JSON repair/retry (T2) and KV-line tier for small
  models (T3); sandboxed `ToolRegistry` (fs_read/fs_write/memory_note/emit_event, risk
  levels, no network, no shell); append-only `ActionLedger` in the shared `conscio.db`;
  minimal `CircuitBreaker` (fixed threshold until the F2 TrustMatrix).
- **`engine.act()` (L1 PROPOSE)** + `engine.attach_adapter()` / `approve()` / `reject()`.
- **`ConsciousnessState.action_lockdown`** persisted via `save_state`/`load_state`.
- **`ModelInfo.has_json_mode` / `ModelInfo.supports_gbnf`** capability flags.
- **README Safety Rules amended** — R3 rewritten for the audited action pipeline; R6–R8 added.

### Notes

- `reflect()` untouched (advisory core preserved). Zero new dependencies.

## [0.9.1] — 2026-06-10

### Fixed

- **`session_rag` property lazy re-initialization** — Setting `engine._session_rag = None` was
  insufficient because the `session_rag` property would re-create a SessionRAG on access. Added
  `_RAG_DISABLED` sentinel class attribute; all test fixtures updated to use it.
  (Fixes `test_recall_graceful_when_rag_unavailable` — 707/707 tests passing.)

### Added

- **CI workflow** — `.github/workflows/ci.yml` with pytest (3.11/3.12 matrix), coverage, and ruff lint.
- **`project.urls`** in pyproject.toml — Homepage, Repository, Issues, Changelog.
- **`ruff` and `mypy`** in dev dependencies.
- **`.gitignore`** — added `*.db`, `*.db-wal`, `*.db-shm`, `*.db-journal`, `.ruff_cache/`, `.mypy_cache/`.
- **`CONTRIBUTING.md`** — development workflow, TDD, PR checklist.
- **`SECURITY.md`** — vulnerability reporting policy.

---

## [0.9.0] — 2026-06-09

### Added

- **Wiring sprint (4 work-packages)**:
  - W1: Metabolic assessment wired into `engine.reflect` state injection.
  - W2: `ContentLayerManager` wired into engine for `recall`/`perceive` delegation.
  - W3: `SessionLifecycle` wired into engine for session persistence hooks.
  - W4: `output_filter` wired into `session_lifecycle` for clean handoff/heartbeat.
- **Test coverage expansion** — new tests for ContentLayerManager, ContentStore FTS internals,
  SessionRAG coverage, GoalGenerator (user goals, cancel, expire), MetaCognition (outcomes,
  critiques), OutputFilter pipeline config, Engine propose_evolution, Models registry, and more.
- **`numpy` added as explicit dependency** in pyproject.toml.
- **Configurable `handoff_dir` and `session_db`** — optional handoff, no longer hardcoded.
- **Shared `SessionRAG` factory module** — `session_rag_factory.py` replaces fragile `__import__` lambda.
- **`k` parameter validation** in `ContentLayerManager.recall()`.

### Fixed

- **`UnboundLocalError` in `record_session_lifecycle`** — initialize heartbeat/handoff before try block.
- **Debug logging** added to bare `except Exception` blocks in session_lifecycle.py.
- **Local-only files removed from git tracking**, `.gitignore` updated.

---

## [0.8.0] — 2026-06-08

### Added

- **Semantic Reconciliation** — contradiction detection and resolution in dream cycle:
  - `axis_pack` — antonym-axis preset loader (e.g. risk/safety, exploration/exploitation).
  - `SemanticEngine` — antonym-axis polarity via pole projection.
  - `ContradictionDetector` — lexical fast-path then axis opposition.
  - `world_model` public `relation`/count reads, `state_log`, contradiction cache.
  - `dreaming` Reconcile sub-phase — semantic contradiction marking.
  - `output_filter` `SemanticDedup` — annotate near-dup blocks, never merge.
- **E2E test** — dream Reconcile + ontological recovery.

### Changed

- `coherence.ontological_score` reads cached flags instead of `world._data` directly.

---

## [0.7.0] — 2026-06-07

### Added

- **Hook-based handoff** — `session:start` injection hook for agent framework integration.
- **Session handoff architecture** documentation.

### Fixed

- **Coherence format guard** — `session_lifecycle` now guards against non-float types (MagicMock, str).

---

## [0.6.0] — 2026-06-07

### Added

- **Voice Presets** — configurable voice/personality profiles for agent communication.
- **ContentLayerManager** — unified content operations (recall, perceive) with session RAG integration.

---

## [0.5.0] — 2026-06-06

### Added

- **Cognitive Modes**:
  - `Shard` enum + deterministic `infer_shard` + `ShardEngine` for cognitive mode switching.
  - `ConsciousnessState.shard` field + injection line in context_manager.
  - Engine infers active shard in `reflect()`, surfaces in state.
  - `TrajectoryVector` — directional cognitive momentum tracking.
  - Shard-aware reflection with shard field in injection.

### Fixed

- **Shard computation timing** — compute shard at reflect-entry, before self-emitted events.
- **`world_model.list_entities`** — revived dead `enrich` call.

---

## [0.4.0] — 2026-06-05

### Added

- **Self-Judgment (entropy + friction + meta-reflect)**:
  - `world_model.entropy(name)` — age/isolation/relevance disorder score.
  - `world_model.prune_by_entropy` + `recently_changed`.
  - `world_model` bounded prediction-error log + `recent_prediction_error_rate`.
  - `dreaming` entropy Prune + Friction (Release → Prune → Friction → Crystallize).
  - `context_manager` `ConsciousnessState.reflection_quality` field + injection line.
  - Engine advisory `meta_confidence` on reflect (Witness loop).
- **Friction matching hardening** — whole-word + min-length guard.

### Fixed

- **Exact `dry_run` parity** in `prune_by_entropy`.
- **Dream prune test** updated to entropy contract (age-compounded staleness).

---

## [0.3.0] — 2026-06-05

### Added

- **Metabolic Consciousness**:
  - `Noosphere` tier model + `ContextManager.metabolic_state`.
  - `DreamCycle` orchestrator + `engine.dream()`.
  - `session_rag` — injectable embedder + `available()` probe + tests.
  - `engine.recall()` — cross-session memory + reflect past-context injection.
  - `output_filter` `DedupBlocks` + `SecretMask` stages, wired into engine.
  - `event_bus.purge_duplicates` — all-time exact-dup collapse.
  - `world_model.prune_stale` — decay then purge stale entities + relations.
  - `session` trigger `dream()` after handoff (Mitosis → Dream).
- **Performance regression guard** — reflect/dream at 10k events + 1k entities.

### Fixed

- **3 bugfixes**: OutputFilter config keys, SessionRAG fallback, EventBus dedup edge case.

---

## [0.2.3] — 2025-06-05

### Added

- **Conscio ↔ agent framework session lifecycle integration** — `record_session_lifecycle`, `format_heartbeat`,
  `format_handoff`, `enrich_with_conscio`, `get_latest_session`.
- **SessionRAG** — semantic search over session DB via Ollama embeddings.
- **AGENTS.md** — boot instructions for AI agents working on Conscio.

---

## [0.2.1] — 2025-06-05

### Fixed

- **OutputFilter pipeline config keys** — `build_pipeline_from_dict` called with incorrect dict keys
  (`"max"` → `"max_lines"`, `"max_chars"` → `"max_width"`).
- **ConsciousnessEngine missing lifecycle cleanup** — added `close()` (idempotent) + context manager.
- **Dead import in `reflect.py`** — removed unused `build_pipeline_from_dict` import.

### Added

- **3 regression tests** for v0.2 fixes (316 tests total).

---

## [0.2.0] — 2025-06-04

### Added

- **ContentStore** — FTS5 BM25 dual-index with RRF merging.
- **EventBus** — deduplicated event bus with SHA-256 content hashing.
- **OutputFilter** — 8-stage text compression pipeline.
- **TokenTracker** — token estimation with per-source tracking.
- **Migrator** — JSON → SQLite migration tool.
- **Engine v0.2 integration** — all v0.2 modules in the `reflect()` pipeline.

---

## [0.1.0] — 2025-06-03

### Added

- **ConsciousnessEngine** — central orchestrator.
- **ContextManager** — mode detection and context budget allocation.
- **ModelRegistry** — model → context → mode mapping.
- **WorldModel** — entity/relation store with predictions and temporal decay.
- **MetaCognition** — confidence tracking, blind spot detection, error patterns.
- **GoalGenerator** — drive-based goal generation with meta-score computation.
- **AutoEvolution** — safe self-modification proposals with human approval gates.
- **InnerMonologue** — reflection/observe/summarize loop.
- 313 tests across 6 test files.

## [3.3.1] - 2026-07-24 — Memory Audit + KG Builder + Auto-Index

### Added

- **KGBuilder** (`conscio.kg_builder`): regex-based entity extraction from
  ContentStore into KnowledgeGraph. URLs, IPs, emails, file paths, tech
  entities, versions, code identifiers. Co-occurrence triples. Incremental
  with checkpoint. No external NLP deps.
- **AutoIndexer** (`conscio.auto_index`): monkey-patches `engine._reflect_once`
  to auto-index cognitive output (world state, anomalies, reflection text)
  into ContentStore. Triggers KG builder every 10 cycles. Clean
  install/uninstall lifecycle.
- **MCP tools**: `conscio.enable_auto_index` and `conscio.kg_build`
- **engine.enable_auto_index()**: one-call activation of both subsystems.

### Fixed

- **P1: EventBus split** — MCP `--storage` unified with daemon
  (`~/.hermes/consciousness/`)
- **P2: Daemon failure loop** — startup no longer deletes events/goals/actions;
  fallback to reflect-only if adapter fails; budget threshold raised
  (max_failure_rate=0.8, min_attempts=6)
- **P3: KG was idle (0 triples)** — KGBuilder populates entities + triples
- **P4: No auto-index** — AutoIndexer captures cognitive cycles in real-time
- Daemon runner: stopped destructive `DELETE FROM events` on startup

### Tests

- 23 new tests (kg_builder + auto_index) — 2622 total, 3 skipped
