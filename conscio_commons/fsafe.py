"""Symlink-safe file access under <root>/wiki and the ONE atomic write function. Spec §1.1, §3.

Every open walks the path component by component from a directory fd with
O_NOFOLLOW (openat). A symlink anywhere -> CommonsError('symlink_refused').
After opening, the fd's real path must sit under realpath(<root>/wiki).

_write_atomic is the only function that writes into wiki/. It checks at RUNTIME
that this process holds the writer lock for that root and that the resolved
destination is under wiki/; otherwise AssertionError. (R3: capture/ is per-client
SQLite append, outside the lock and outside this function.)
Linux-tested only (§B5).
"""
from __future__ import annotations

import errno
import os
import secrets
from pathlib import Path

from .errors import CommonsError

# root realpath -> fd of the held .writer.lock (set only by writer.WriterLock)
_HELD_LOCKS: dict[str, int] = {}

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


def _fd_path(fd: int) -> str:
    return os.readlink(f"/proc/self/fd/{fd}")


def _under(path: str, base: str) -> bool:
    return path == base or path.startswith(base.rstrip("/") + "/")


def _open_dir_chain(base: Path, parts: list[str], *, create: bool) -> int:
    """Open base (which itself must not be a symlink) then each dir in parts, no symlinks."""
    parent = os.path.dirname(str(base)) or "/"
    pfd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fd = os.open(os.path.basename(str(base)), _DIR_FLAGS, dir_fd=pfd)
        except OSError as e:
            if e.errno in (errno.ELOOP, errno.ENOTDIR):
                raise CommonsError("symlink_refused", f"{base} is a symlink") from None
            raise
    finally:
        os.close(pfd)
    for name in parts:
        try:
            nfd = os.open(name, _DIR_FLAGS, dir_fd=fd)
        except FileNotFoundError:
            if not create:
                os.close(fd)
                raise
            try:
                os.mkdir(name, 0o755, dir_fd=fd)
            except FileExistsError:
                pass
            try:
                nfd = os.open(name, _DIR_FLAGS, dir_fd=fd)
            except OSError as e:
                os.close(fd)
                if e.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise CommonsError("symlink_refused", f"symlink in path at {name!r}") from None
                raise
        except OSError as e:
            os.close(fd)
            if e.errno in (errno.ELOOP, errno.ENOTDIR):
                raise CommonsError("symlink_refused", f"symlink in path at {name!r}") from None
            raise
        os.close(fd)
        fd = nfd
    return fd


def read_bytes(base: Path, rel: str) -> bytes | None:
    """Read base/rel without following any symlink. None when the file does not exist."""
    parts = rel.split("/")
    try:
        dfd = _open_dir_chain(base, parts[:-1], create=False)
    except FileNotFoundError:
        return None
    try:
        try:
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), dir_fd=dfd)
        except FileNotFoundError:
            return None
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise CommonsError("symlink_refused", f"{rel} is a symlink") from None
            raise
        try:
            real = _fd_path(fd)
            if not _under(real, os.path.realpath(base)):
                raise CommonsError("symlink_refused", f"{rel} resolves outside {base}")
            import stat as _st
            if not _st.S_ISREG(os.fstat(fd).st_mode):
                raise CommonsError("bad_format", f"{rel} is not a regular file")
            chunks = []
            while True:
                b = os.read(fd, 1 << 20)
                if not b:
                    break
                chunks.append(b)
            return b"".join(chunks)
        finally:
            os.close(fd)
    finally:
        os.close(dfd)


def held_lock(root: Path) -> bool:
    fd = _HELD_LOCKS.get(os.path.realpath(root))
    if fd is None:
        return False
    try:
        os.fstat(fd)
    except OSError:
        return False
    return True


def _write_atomic(root: Path, rel: str, data: bytes) -> None:
    """THE write into <root>/wiki: tmp + fsync + rename + fsync(dir), via openat/O_NOFOLLOW."""
    root = Path(root)
    if not held_lock(root):
        raise AssertionError("_write_atomic called without holding the writer lock")
    wiki = root / "wiki"
    real_wiki = os.path.realpath(wiki)
    if not _under(real_wiki, os.path.realpath(root)) or os.path.islink(wiki):
        raise AssertionError("wiki/ is not a plain directory under the root")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise AssertionError(f"bad relative path {rel!r}")
    dfd = _open_dir_chain(wiki, parts[:-1], create=True)
    try:
        if not _under(_fd_path(dfd), real_wiki):
            raise AssertionError("destination resolved outside wiki/")
        # the final name must not be a symlink either (rename would replace it, but refuse loudly)
        try:
            st = os.stat(parts[-1], dir_fd=dfd, follow_symlinks=False)
            import stat as _st
            if _st.S_ISLNK(st.st_mode):
                raise CommonsError("symlink_refused", f"{rel} is a symlink")
        except FileNotFoundError:
            pass
        tmp = f".tmp-{secrets.token_hex(8)}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=dfd)
        try:
            view = memoryview(data)
            while view:
                n = os.write(fd, view)
                view = view[n:]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.rename(tmp, parts[-1], src_dir_fd=dfd, dst_dir_fd=dfd)
        os.fsync(dfd)
    finally:
        os.close(dfd)


def walk_pages(wiki: Path):
    """Yield (key, relpath, kind) for every *.md under wiki/ without following symlinks.

    key = relpath without .md; kind: 'file' or 'symlink' (symlinks are reported, never entered)."""
    wiki = Path(wiki)
    if not wiki.is_dir() or wiki.is_symlink():
        return
    stack = [("", str(wiki))]
    while stack:
        rel, path = stack.pop()
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            if e.name.startswith("."):          # .git, .tmp-*, hidden: never pages
                continue
            r = f"{rel}/{e.name}" if rel else e.name
            if e.is_symlink():
                yield (r.removesuffix(".md"), r, "symlink")
            elif e.is_dir(follow_symlinks=False):
                stack.append((r, e.path))
            elif e.is_file(follow_symlinks=False) and e.name.endswith(".md"):
                yield (r[:-3], r, "file")
