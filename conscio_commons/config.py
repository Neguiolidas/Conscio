"""<root>/commons.yaml: owners, n_emissores_regra, verifiable repos. R4.

The file must be a regular file (not a symlink), mode 0600 and owned by the user the
writer runs as; otherwise the writer refuses to start (config_insecure). Its sha256 is
shown in commons_status so a change is visible. In v4.13 this protects against
accidents, not against another process of the same OS user (spec §2.4 [B2]).
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .errors import CommonsError
from .page import KEY_RE

_NAME = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@dataclass
class Config:
    host_id: str
    owners: list[str] = field(default_factory=list)
    n_emissores_regra: int = 2
    repos: dict[str, str] = field(default_factory=dict)
    sha256: str = ""


def path(root: Path) -> Path:
    return Path(root) / "commons.yaml"


def is_blank(value: str | os.PathLike) -> bool:
    """Empty or whitespace only. Path("") is ".", so a blank path must never reach the disk."""
    return not str(value).strip()


def require_path(value: str | os.PathLike, flag: str, field: str) -> Path:
    if is_blank(value):
        raise CommonsError("bad_request", f"{flag} is empty: give a path, or '.' for the current directory",
                           field=field)
    return Path(value)


# Every path-valued argument of the CLI and the mcp route, by argparse dest.
PATH_FLAGS = {"root": "--root", "storage": "--storage", "key_storage": "--key-storage", "space": "--space",
              "path": "--path", "corpo_file": "--corpo-file"}


def check_path_args(args: dict) -> None:
    """Refuse every explicit blank path argument before anything touches the disk.
    An omitted argument (None) is not checked."""
    for dest, flag in PATH_FLAGS.items():
        if args.get(dest) is not None:
            require_path(args[dest], flag, dest)
    fields = args.get("fields")
    if isinstance(fields, str) and fields.startswith("@"):      # --fields @FILE reads that file
        require_path(fields[1:], "--fields", "fields")


def check_permissions(p: Path) -> None:
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        raise CommonsError("config_insecure", f"{p} is missing; run `commons init`") from None
    if not stat.S_ISREG(st.st_mode):
        raise CommonsError("config_insecure", f"{p} is not a regular file")
    if st.st_uid != os.geteuid():
        raise CommonsError("config_insecure", f"{p} is owned by uid {st.st_uid}, not the writer's uid {os.geteuid()}")
    if stat.S_IMODE(st.st_mode) & 0o077:
        raise CommonsError("config_insecure", f"{p} has mode {stat.S_IMODE(st.st_mode):o}; must be 0600")


def problem(cfg: Config) -> tuple[str, str] | None:
    """The first reason load() would refuse this config, as (field, message); None if it is valid.
    load() and save() both use it, so no command can write a config that load() then refuses."""
    for o in cfg.owners:
        if not KEY_RE.fullmatch(o):
            return "owner", f"bad owner key {o!r}"
    n = cfg.n_emissores_regra
    if not isinstance(n, int) or isinstance(n, bool) or n < 2:
        return "n_emissores_regra", "n_emissores_regra must be an int >= 2"
    for name in cfg.repos:
        if not _NAME.fullmatch(name):
            return "name", f"bad repo name {name!r}: use 1-64 letters, digits, '.', '_' or '-'"
    if cfg.host_id and not _NAME.fullmatch(cfg.host_id):
        return "host_id", f"bad host_id {cfg.host_id!r}"
    return None


def load(root: Path, *, strict: bool = True) -> Config:
    p = path(root)
    if strict:
        check_permissions(p)
    raw = p.read_bytes()
    try:
        d = yaml.safe_load(raw) or {}
    except yaml.YAMLError as e:
        raise CommonsError("config_insecure", f"commons.yaml is not valid YAML: {e}") from None
    cfg = Config(host_id=str(d.get("host_id") or ""),
                 owners=[str(x) for x in (d.get("owners") or [])],
                 n_emissores_regra=d.get("n_emissores_regra", 2),
                 repos={str(k): str(v) for k, v in (d.get("repos") or {}).items()},
                 sha256=hashlib.sha256(raw).hexdigest())
    found = problem(cfg)
    if found:
        raise CommonsError("config_insecure", found[1])
    return cfg


def save(root: Path, cfg: Config) -> None:
    found = problem(cfg)
    if found:  # refused before the file is touched: a config load() would reject is never written
        raise CommonsError("bad_request", found[1], field=found[0])
    d = {"commons_config": 1, "host_id": cfg.host_id, "owners": cfg.owners,
         "n_emissores_regra": cfg.n_emissores_regra, "repos": cfg.repos}
    p = path(root)
    tmp = p.with_name(".commons.yaml.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        yaml.safe_dump(d, f, sort_keys=True, allow_unicode=True)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def new(root: Path) -> Config:
    return Config(host_id=uuid.uuid4().hex[:12])
