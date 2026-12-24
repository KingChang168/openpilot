"""Remembers the last successful build, so a boot with nothing to build can skip scons.

Checking an up to date tree takes scons over ten seconds on the device. The stamp is only trusted when the checkout is
clean at the same commit, the OS and Python are the same, and every file scons built is still the one it left behind.
Anything else, including an error while checking, means a normal build.
"""
import json
import os
import subprocess
import sys

STAMP_FILE = ".build_stamp"


def _build_key(basedir: str) -> str | None:
  """Identifies the sources and toolchain, or None if the checkout has local changes."""
  def git(*args: str) -> str:
    return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=basedir, encoding="utf8", stderr=subprocess.DEVNULL, timeout=20).strip()

  # a submodule at another commit or with edited files counts as a change, its untracked build products don't
  if git("status", "--porcelain", "--ignore-submodules=untracked"):
    return None
  try:
    with open("/VERSION") as f:
      os_version = f.read().strip()
  except FileNotFoundError:
    os_version = ""
  return "\n".join([git("rev-parse", "HEAD"), os_version, sys.version])


def _file_state(path: str) -> list[int]:
  st = os.stat(path)
  return [st.st_size, st.st_mtime_ns]


def is_current(basedir: str) -> bool:
  try:
    with open(os.path.join(basedir, STAMP_FILE)) as f:
      stamp = json.load(f)
    outputs = stamp["outputs"]
    return len(outputs) > 0 and all(_file_state(os.path.join(basedir, path)) == state for path, state in outputs.items()) and \
           stamp["key"] == _build_key(basedir)
  except Exception:
    return False


def clear(basedir: str) -> None:
  try:
    os.unlink(os.path.join(basedir, STAMP_FILE))
  except FileNotFoundError:
    pass


def write(basedir: str, outputs_list: str) -> None:
  """Call after a successful build is synced to disk. outputs_list has one built file per line."""
  tmp = os.path.join(basedir, STAMP_FILE + ".tmp")
  try:
    if (key := _build_key(basedir)) is None:
      return
    with open(outputs_list) as f:
      outputs = {path: _file_state(os.path.join(basedir, path)) for path in f.read().splitlines()}
    with open(tmp, "w") as f:
      json.dump({"key": key, "outputs": outputs}, f)
      f.flush()
      os.fsync(f.fileno())
    os.replace(tmp, os.path.join(basedir, STAMP_FILE))
  except Exception as e:
    print(f"not saving build stamp: {e!r}")
