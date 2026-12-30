"""Vulture whitelist — public API, dispatch methods, sqlite3 idioms, and constants
that are used externally or by convention but not detectable by static analysis."""

# ── agency ──────────────────────────────────────────────────────────
from conscio.agency.gateway import OutputGateway, coerce

coerce
OutputGateway.attach_ledger

from conscio.agency.fallback_adapter import FallbackAdapter

FallbackAdapter.current_model

from conscio.agency.fallback_multi import MultiProviderFallbackAdapter

MultiProviderFallbackAdapter.current_model
MultiProviderFallbackAdapter.current_provider

from conscio.agency.intercepter import Intercepter

Intercepter.register_function
Intercepter.get_variable
Intercepter.clear_variables

from conscio.agency.ledger import ActionLedger

ActionLedger.row_factory

from conscio.agency.skills import SkillLibrary

SkillLibrary.row_factory

# ── auto_evolution ──────────────────────────────────────────────────
from conscio.auto_evolution import AutoEvolution, EvolutionType

EvolutionType.PROMPT_ADJUST
EvolutionType.CONFIG_CHANGE
AutoEvolution.mark_applied
AutoEvolution.mark_rolled_back
AutoEvolution.recent_proposals

# ── auto_index ───────────────────────────────────────────────────────
from conscio.auto_index import AutoIndexer

AutoIndexer.uninstall

# ── axis_pack ───────────────────────────────────────────────────────
from conscio.axis_pack import available_axis_packs

available_axis_packs

# ── content_store ────────────────────────────────────────────────────
from conscio.content_store import ContentStore, _IndexedChunk

_IndexedChunk.indexed_at
ContentStore.row_factory
ContentStore.rebuild_db
ContentStore.list_tombstones
ContentStore._stale_source_ids

# ── context_manager ─────────────────────────────────────────────────
from conscio.context_manager import ContextManager

ContextManager.get_off_context_path

# ── daemon ───────────────────────────────────────────────────────────
from conscio.daemon import DaemonRunner

DaemonRunner.should_stop

# ── dedup ────────────────────────────────────────────────────────────
from conscio.dedup import Deduplicator

Deduplicator.is_near_duplicate

# ── engine ───────────────────────────────────────────────────────────
from conscio.engine import ConsciousnessEngine

ConsciousnessEngine.structural_delta
ConsciousnessEngine.structural_freshness
ConsciousnessEngine.propose_evolution
ConsciousnessEngine.health_check
ConsciousnessEngine.token_summary
# v3.8 DeepMiner — agnostic tool-observation API (MCP tools + external agents)
ConsciousnessEngine.observe
# v4.0 BUG-08 — embedder push surface; the MCP server uses Bindings._feed,
# so nothing in-tree calls this. Contract pinned by tests/test_engine_advisory.py.
ConsciousnessEngine.feed
ConsciousnessEngine.recall_observations
ConsciousnessEngine.compress_observations
ConsciousnessEngine.set_session

# ── entity_detector ──────────────────────────────────────────────────
from conscio.entity_detector import EntityDetector

EntityDetector.detect_and_store

# ── event_bus ────────────────────────────────────────────────────────
from conscio.event_bus import PRIORITY_CRITICAL, PRIORITY_TRIVIAL, EventBus

PRIORITY_CRITICAL
PRIORITY_TRIVIAL
EventBus.row_factory
EventBus.emit_batch
EventBus.recent_errors
EventBus.recent_anomalies
EventBus.mark_duplicate

# ── failure ──────────────────────────────────────────────────────────
from conscio.failure import FailureGovernor

FailureGovernor.is_open
FailureGovernor.reset

# ── goal_generator ───────────────────────────────────────────────────
from conscio.goal_generator import GoalGenerator, GoalOrigin

GoalOrigin.META_ERROR
GoalOrigin.SELF_PROMPT
GoalOrigin.COMPACTION
GoalGenerator.add_user_goal
GoalGenerator.expire_stale

# ── hub ──────────────────────────────────────────────────────────────
from conscio.hub.server import HubHandler

HubHandler.log_message
HubHandler.do_GET
HubHandler.do_POST
HubHandler.do_PUT

# ── installer ────────────────────────────────────────────────────────
from conscio.installer.extras import Extra

Extra.optional_dep
from conscio.installer.hostcfg import write_claude_code

write_claude_code

# ── integrations ─────────────────────────────────────────────────────
from conscio.integrations.neurata import NeurataBridge

NeurataBridge.deposit
NeurataBridge.shelf_insights

# ── kg_builder ───────────────────────────────────────────────────────
from conscio.kg_builder import ExtractionResult

ExtractionResult

# ── liaison ──────────────────────────────────────────────────────────
from conscio.liaison.mailbox import Mailbox

Mailbox.row_factory

# ── migrate ───────────────────────────────────────────────────────────
from conscio.migrate import Migrator

Migrator.row_factory
Migrator.migrate_all
Migrator.migration_log
Migrator.table_counts

# ── miner ────────────────────────────────────────────────────────────
from conscio.miner import Miner

Miner.ingest_conversation

# ── models ───────────────────────────────────────────────────────────
from conscio.models import ModelRegistry

ModelRegistry.context_for_consciousness
ModelRegistry.all_models

# ── noosphere ────────────────────────────────────────────────────────
from conscio.noosphere.catalog import Catalog

Catalog.row_factory

from conscio.noosphere.publish import Publisher

Publisher.row_factory

from conscio.noosphere.quarantine import Quarantine, QuarantineRow

QuarantineRow.last_trial_ts
QuarantineRow.last_trial_result
QuarantineRow.last_trial_error
Quarantine.row_factory

from conscio.noosphere.record_catalog import RecordCatalog

RecordCatalog.row_factory

from conscio.noosphere.record_publish import RecordPublisher

RecordPublisher.row_factory

# ── observatory ─────────────────────────────────────────────────────
from conscio.observatory.liaison_view import LiaisonProjection

LiaisonProjection.row_factory

from conscio.observatory.projection import Projection

Projection.row_factory

from conscio.observatory.society import SocietyProjection

SocietyProjection.row_factory

from conscio.observatory.knowledge_view import KnowledgeProjection

KnowledgeProjection

from conscio.observatory.structural_view import StructuralProjection

StructuralProjection
StructuralProjection.drift_timeline
StructuralProjection.freshness
StructuralProjection.graph

# ── output_filter ────────────────────────────────────────────────────
from conscio.output_filter import FilterPipeline

FilterPipeline.remove_stage
FilterPipeline.list_stages
build_pipeline_from_config  # noqa: F821

# ── prompt_zones ─────────────────────────────────────────────────────
from conscio.prompt_zones import PromptZones

PromptZones.stable_hash

# ── session_rag ──────────────────────────────────────────────────────
from conscio.session_rag import SessionRAG, SessionVectorStore

SessionVectorStore.reindex_required
SessionRAG.index_recent_sessions

# ── token_account ────────────────────────────────────────────────────
from conscio.token_account import TokenAccount

TokenAccount
TokenAccount.rotate

# ── token_tracker ────────────────────────────────────────────────────
from conscio.token_tracker import TokenTracker

TokenTracker.record_simple
TokenTracker.budget_status

# ── voice_preset ─────────────────────────────────────────────────────
from conscio.voice_preset import available_presets

available_presets

# ── wings ────────────────────────────────────────────────────────────
from conscio.wings import WingManager

WingManager.delete_drawer

# ── workspace ────────────────────────────────────────────────────────
from conscio.workspace import WorkspaceContext

WorkspaceContext.recheck_each_cycle

# ── world_model ──────────────────────────────────────────────────────
from conscio.world_model import WorldModel

WorldModel.get_entity
WorldModel.list_relations
WorldModel.subgraph
WorldModel.prune_stale
WorldModel.record_prediction

# ── gates (v3.0) ────────────────────────────────────────────────────
from conscio.gates import COUNCIL_ROLES, COUNCIL_VOTES, council_trait_scores

COUNCIL_ROLES
COUNCIL_VOTES
# Public API since 4.11.0 (documented in USAGE.md and tested in
# test_council_round2.py): pure per-voice trait scores, no engine needed.
# Lives in conscio.gates and re-exported by conscio/__init__ next to its
# sibling council(), so both conscio.council_trait_scores and
# conscio.gates.council_trait_scores resolve.
council_trait_scores

# ── pipelines (v3.0) ───────────────────────────────────────────────
from conscio.pipelines import PROMOTION_GATES

PROMOTION_GATES

# ── knowledge store (v3.6) ─────────────────────────────────────────
from conscio.content_store import IndexResult
from conscio.embedding_pipeline import EmbeddingPipeline

# Part of the IndexResult contract returned by index_ex() to callers/tests.
IndexResult.chunks_added
# Single-chunk entry point kept beside embed_batch() for callers that embed
# one item at a time (ingestion itself now goes through embed_batch).
EmbeddingPipeline.embed_chunk

# ── observation store (v3.8) ────────────────────────────────────────
from conscio.obsstore import read_observation

# The single-row reader of the DeepMiner store: the read path callers use is
# search_observations(), but reversibility is the point of the store and this
# is how a caller (and every test) gets one observation back whole.
read_observation

# ── liaison (v4.2.0 — A2A native watchdog / agents / routing) ───────
# Public surface used by tests/test_liaison_a2a.py and tests/test_liaison_agents.py;
# vulture can't see cross-package test imports.
from conscio.liaison import a2a, agents, watcher

a2a.route_and_send       # called by tests/test_liaison_a2a.py
a2a.delta_ack_for        # called by tests/test_liaison_a2a.py
agents.register_agent    # called by tests/test_liaison_agents.py
agents.unregister        # called by tests/test_liaison_agents.py
agents.discover          # alias kept for the public API contract; tests cover it
watcher.OUTBOX_NAME      # module-level constant for the handoff filename convention
watcher._read_since      # helper retained for callers importing the per-peer cursor API

# ── squads (v4.4) ──────────────────────────────────────────────
from conscio.squads._base import PROCEED, HOLD, VETO
PROCEED
HOLD
VETO

# ── relay v4.5 (reactor / relay_net / roles / halls / mailbox quarentena) ─
# Public API surface: consumed by MCP server, observatory, CLI, systemd
# wrappers and tests/test_liaison_*.py — vulture can't see cross-package
# consumers, so these are the exported contracts, not dead code.
from conscio.liaison import halls, mailbox, relay, roles

halls.get_hall             # single-hall reader (tests + futuras tools MCP)
halls.is_member            # membership check (tests/MCP hall_join/list)
relay.envelope_of          # envelope extraction (tests + observatory inbox)
roles.VALID_PAPELS         # role vocabulary (tests)
HallsProjection            # observatory projection class (server via route)
HallsProjection.hall_members  # used by /api route (server.py)
HallsProjection.mailboxes     # used by /api/mailboxes route
LiaisonProjection.relay_inbox # used by /api/relay/inbox route

# ── noosphere home un-coupling (v4.5.3) ─────────────────────────────
# hermes_home: backward-compat alias of conscio_home. Pinned by
# tests/test_noosphere_paths.py + tests/test_hermes_home_expansion.py; kept so
# pre-4.5.3 callers importing it don't break after the neutral-home move.
from conscio.noosphere.paths import hermes_home  # noqa: F401

hermes_home

# ── v4.6 honestidade verificável ────────────────────────────────────────
# Estes NÃO são falso-positivo de vulture: eles realmente não têm chamador de
# produção nesta versão, e isso é a entrega declarada, não um esquecimento. O
# CHANGELOG diz o mesmo na seção "O que esta versão NÃO entrega". Entram aqui
# com o motivo à mão, um a um, para que remover a linha seja a pergunta certa
# quando o produtor do desfecho for escrito.
from conscio.agency import outcome as _outcome
from conscio.agency.act import apply_outcome_to_trust
from conscio.agency.ledger import ActionLedger
from conscio.honesty import reaction as _reaction

apply_outcome_to_trust      # espera o reconhecedor produzir desfecho de AÇÃO
ActionLedger.set_outcome    # idem: quem resolve a pendência ainda não existe
ActionLedger.pending_outcomes  # leitura da fila, consumida quando o laço fechar
_outcome.OUT_OF_SCOPE       # vocabulário: linha anterior à v4.6, lido no ledger
_outcome.TERMINAL           # vocabulário: conjunto dos desfechos terminais
_reaction.read_reaction     # γ com PESO ZERO até o portão de corpus (C5b)
_reaction.attribute         # idem — ligar sem o portão violaria o próprio PRD

# ── v4.6 E3: despachantes ───────────────────────────────────────────────
# Os defs individuais deixaram de ser ANUNCIADOS quando o despachante assumiu,
# mas não viraram código morto: são a documentação de cada op e, por
# tests/test_mcp_dispatch_contract.py, o contrato contra o qual o enum do
# despachante é conferido. Vulture não enxerga tests/, daí a linha aqui. Se
# aquele teste for removido, estes viram dead code de verdade e a resposta
# certa passa a ser apagá-los, não manter esta entrada.
from conscio.mcp.schemas import HALL_TOOL_DEFS, RELAY_TOOL_DEFS

HALL_TOOL_DEFS
RELAY_TOOL_DEFS

# v4.7 calibration surface — used by tests and future consumers; the
# methods are the public API of their modules (get_signature feeds the
# vector-space validation path, brier_score is the P2 refit input,
# get_by_event_id is the capture-hook lookup).
conscio.embedding.EmbeddingProvider.get_signature
conscio.meta_cognition.MetaCognition.brier_score
conscio.outcomes.OutcomeStore.get_by_event_id
conscio.vector_backend.VectorBackend.get_signature
conscio.vector_backend.SqliteVecBackend.get_signature

# v4.7.1 identity surface — HostIdentity.is_empty is the absence-contract
# predicate used by callers to branch on source=none; resolve_identity_env
# is the tier-2 resolver (flag > env) wired in main() and kept as the
# public API even though resolve_full_identity wraps it.
conscio.mcp.host_identity.HostIdentity.is_empty
conscio.mcp.server.resolve_identity_env
# v4.8 council judge question hash (T3; kept by T5, A59)
# question_sha256 is the frozen benchmark invariant: its only callers
# are the test-suite harnesses (tests/ is not scanned by vulture).
# T5 consumed the JudgeVerdict-field entries of the T3 block; this one
# symbol outlived the block and is kept (existing entry, not new)
# until a production consumer exists.
from conscio.judge import question_sha256

question_sha256



# v4.9 calibration / model_providers_json_check public API
brier  # noqa: F821
JSON_PATH  # noqa: F821



# urllib calls these handler methods by name — the no-redirect opener in
# conscio/http_safety.py overrides redirect_request and urllib invokes it
# from HTTPRedirectHandler.http_error_302; no Python caller exists by design.
from conscio.http_safety import _NoRedirectHandler
_NoRedirectHandler.redirect_request
newurl  # noqa: F821  # parameter of redirect_request: passed by urllib


# Conscio Commons public surface: capture.dump is the comparable-content
# helper tests and equality checks call; errors.http maps codes to HTTP
# status for the network transport; DECLARED_OPTIONAL and Page.to_bytes are
# format API. row_factory is the sqlite3 idiom (assignment has the effect).
from conscio_commons.capture import dump as _commons_dump
from conscio_commons.errors import CommonsError as _CommonsError
from conscio_commons.page import DECLARED_OPTIONAL, Page as _CommonsPage

_commons_dump
_CommonsError.http
DECLARED_OPTIONAL
_CommonsPage.to_bytes
row_factory  # noqa: F821
