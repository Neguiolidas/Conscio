"""Error taxonomy shared by the CLI, the local MCP and (from v4.14) /v1. Spec §5.1.

Success: {"ok": true, "result": ..., "warnings": [...]}
Error:   {"ok": false, "error": {"code", "message", "field"?, "retryable", "action"?, ...}}
Rule: no error ever becomes an empty result.
"""
from __future__ import annotations

# code -> (http status, retryable)
CODES: dict[str, tuple[int, bool]] = {}
for _c in ("bad_id", "symlink_refused", "bad_format", "bad_yaml", "no_frontmatter", "bad_field",
           "bad_origem", "bad_confianca", "tipo_mismatch", "id_mismatch", "bad_body",
           "commons_unsupported", "bad_request"):
    CODES[_c] = (400, False)
CODES["unauthorized"] = (401, False)
CODES["forbidden"] = (403, False)
CODES["signer_not_owner"] = (403, False)
CODES["not_found"] = (404, False)
CODES["duplicate_request"] = (409, False)
CODES["wiki_divergente"] = (409, False)
CODES["cursor_expired"] = (410, False)
CODES["version_mismatch"] = (412, False)
CODES["exists"] = (412, False)
CODES["too_large"] = (413, False)
for _c in ("needs_evidence", "rule_from_tool_result", "origem_not_allowed", "supersede_target_missing",
           "supersede_cross_type", "supersede_cycle", "signature_invalid", "current_page_unreadable"):
    CODES[_c] = (422, False)
CODES["precondition_required"] = (428, False)
CODES["writer_timeout"] = (503, True)
CODES["index_unavailable"] = (503, True)
CODES["git_failed"] = (500, True)
CODES["io_error"] = (500, True)
CODES["config_insecure"] = (500, False)      # R4: commons.yaml not 0600 / not owned by the writer's user

WARNINGS = ("already_applied", "autor_ignored", "ref_nao_verificavel", "regra_proposta")


class CommonsError(Exception):
    def __init__(self, code: str, message: str, *, field: str | None = None, **extra):
        if code not in CODES:
            raise ValueError(f"unknown error code {code!r}")
        super().__init__(message)
        self.code, self.message, self.field, self.extra = code, message, field, extra

    @property
    def http(self) -> int:
        return CODES[self.code][0]

    def to_dict(self) -> dict:
        e = {"code": self.code, "message": self.message, "retryable": CODES[self.code][1]}
        if self.field:
            e["field"] = self.field
        e.update({k: v for k, v in self.extra.items() if v is not None})
        return {"ok": False, "error": e}


def ok(result, warnings=None) -> dict:
    return {"ok": True, "result": result, "warnings": list(warnings or [])}


def warn(code: str, message: str, **extra) -> dict:
    assert code in WARNINGS, code
    d = {"code": code, "message": message}
    d.update(extra)
    return d
