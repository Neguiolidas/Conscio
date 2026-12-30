"""Shared fixtures. Every Commons root lives under pytest's tmp_path on local disk (/tmp): SQLite on
the FUSE /workspace gave a Bus error."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(HERE))

from conscio_commons import writer as W
from conscio_commons.api import Commons, Identity

PYEXE = sys.executable


def ident(label="tester@host"):
    return Identity(f"agent:{uuid.uuid4()}", label)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv(W.CRASH_ENV, raising=False)
    monkeypatch.setenv("COMMONS_WRITER_WAIT_S", "60")


@pytest.fixture
def root(tmp_path):
    assert str(tmp_path).startswith("/tmp"), tmp_path
    r = tmp_path / "commons"
    W.init_root(r)
    return r


@pytest.fixture
def cm(root):
    return Commons(root, ident("agente-a@host"), via="mcp")


def mk(cm, pid, corpo="corpo\n", **fields):
    fields.setdefault("titulo", "título " + pid.rsplit("/", 1)[-1])
    fields.setdefault("origem", "agent")
    r = cm.write(pid, fields, corpo, create_only=True)
    assert r["ok"], r
    return r


def upd(cm, pid, corpo, **fields):
    cur = cm.read(pid)
    assert cur["ok"], cur
    d = dict(cur["result"]["declarado"])
    d.update(fields)
    return cm.write(pid, d, corpo, expected_version=cur["result"]["carimbo"]["versao"])


def code(env):
    assert not env["ok"], env
    return env["error"]["code"]


def env_py(**extra):
    e = dict(os.environ)
    e["PYTHONPATH"] = str(HERE) + os.pathsep + e.get("PYTHONPATH", "")
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    e.update(extra)
    return e


def run_cli(root, *args, input=None, env=None):
    return subprocess.run([PYEXE, "-m", "conscio_commons", "--root", str(root), *args], input=input,
                          capture_output=True, text=True, env=env or env_py(), cwd=str(HERE))


def sync(root):
    r = Commons(root, ident()).sync()
    assert r["ok"], r
