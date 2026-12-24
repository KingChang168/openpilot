import os
import subprocess
import tempfile
import unittest

from openpilot.system.manager import build_stamp


class TestBuildStamp(unittest.TestCase):
  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.repo = os.path.join(tmp.name, "repo")
    os.mkdir(self.repo)
    self.outputs_list = os.path.join(tmp.name, "outputs")
    self.git("init", "-q")
    self.put("source.c", "int a;")
    self.put(".gitignore", "*.o\n.build_stamp*\n")
    self.commit()
    self.put("source.o", "built")
    self.put(self.outputs_list, "source.o\n")

  def git(self, *args):
    subprocess.check_call(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args], cwd=self.repo)

  def put(self, path, text):
    with open(os.path.join(self.repo, path), "w") as f:
      f.write(text)

  def commit(self):
    self.git("add", "-A")
    self.git("commit", "-qm", "change")

  def write(self):
    build_stamp.write(self.repo, self.outputs_list)

  def test_unchanged_tree_is_current(self):
    assert not build_stamp.is_current(self.repo)
    self.write()
    assert build_stamp.is_current(self.repo)
    build_stamp.clear(self.repo)
    build_stamp.clear(self.repo)
    assert not build_stamp.is_current(self.repo)

  def test_new_commit_needs_a_build(self):
    self.write()
    self.put("source.c", "int b;")
    self.commit()
    assert not build_stamp.is_current(self.repo)

  def test_local_changes_need_a_build(self):
    self.write()
    self.put("source.c", "int changed;")
    assert not build_stamp.is_current(self.repo)
    self.git("checkout", "-q", "source.c")
    assert build_stamp.is_current(self.repo)
    self.put("new.c", "")
    assert not build_stamp.is_current(self.repo)

  def test_dirty_tree_is_never_stamped(self):
    self.put("source.c", "int changed;")
    self.write()
    assert not os.path.exists(os.path.join(self.repo, build_stamp.STAMP_FILE))

  def test_missing_or_changed_output_needs_a_build(self):
    self.write()
    self.put("source.o", "truncated or rebuilt")
    assert not build_stamp.is_current(self.repo)
    self.write()
    os.unlink(os.path.join(self.repo, "source.o"))
    assert not build_stamp.is_current(self.repo)

  def test_broken_stamp_needs_a_build(self):
    for text in ("", "{", "[]", "{}", '{"key": "", "outputs": {}}'):
      self.put(build_stamp.STAMP_FILE, text)
      assert not build_stamp.is_current(self.repo), text


if __name__ == "__main__":
  unittest.main()
