import os
import tempfile
import unittest
from unittest.mock import patch

from openpilot.system.updated import updated

NEW, OLD = ("master", "new"), ("master", "old")


class TestAlreadyDownloaded(unittest.TestCase):
  def check(self, base, merged, finalized=None, dirty=""):
    """Returns whether the fetch is skipped, and whether a finalized update is still set to install."""
    with tempfile.TemporaryDirectory() as root:
      paths = {name: os.path.join(root, name) for name in ("base", "merged", "finalized")}
      for path in paths.values():
        os.mkdir(path)
      flag = os.path.join(paths["finalized"], ".overlay_consistent")
      if finalized is not None:
        open(flag, "w").close()
      heads = {paths["base"]: base, paths["merged"]: merged, paths["finalized"]: finalized}

      updater = updated.Updater.__new__(updated.Updater)
      updater.branches = {"master": "new", "other": "x"}
      with patch.multiple(updated, BASEDIR=paths["base"], OVERLAY_MERGED=paths["merged"], FINALIZED=paths["finalized"]), \
           patch.object(updated.os, "sync", create=True), patch.object(updated, "run", return_value=dirty), \
           patch.object(updated.Updater, "target_branch", "master"), \
           patch.object(updater, "get_branch", lambda path: heads[path][0]), \
           patch.object(updater, "get_commit_hash", lambda path: heads[path][1]):
        return updater.already_downloaded(), os.path.exists(flag)

  def test_running_the_latest_version(self):
    assert self.check(NEW, NEW) == (True, False)

  def test_new_version_is_fetched(self):
    assert self.check(OLD, OLD) == (False, False)
    assert self.check(("other", "x"), ("other", "x")) == (False, False)

  def test_finalized_update_is_kept(self):
    assert self.check(OLD, NEW, NEW) == (True, True)

  def test_interrupted_fetch_is_repeated(self):
    assert self.check(OLD, NEW) == (False, False)

  def test_leftover_finalized_version_is_not_installed(self):
    assert self.check(NEW, NEW, ("other", "x")) == (True, False)
    assert self.check(NEW, NEW, NEW) == (True, False)

  def test_overlay_at_another_version_is_cleaned_up(self):
    assert self.check(NEW, ("other", "x"), ("other", "x"))[0] is False

  def test_modified_checkout_is_repaired(self):
    assert self.check(NEW, NEW, dirty=" M opendbc_repo") == (False, False)


if __name__ == "__main__":
  unittest.main()
