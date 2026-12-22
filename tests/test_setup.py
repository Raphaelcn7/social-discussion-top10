"""Installation and query checks without accessing user profiles or the network."""
import argparse
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import setup_skill as setup
import local_browser as local


class SetupTests(unittest.TestCase):
    def test_install_twice_and_protect_modified_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)/"带空格 的目录"/setup.NAME
            self.assertEqual(setup.install_files(target), "installed")
            self.assertEqual({p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()},
                             set(setup.FILES))
            self.assertEqual(setup.install_files(target), "unchanged")
            (target/"SKILL.md").write_text("personal",encoding="utf-8")
            with self.assertRaises(RuntimeError):
                setup.install_files(target)
            self.assertEqual((target/"SKILL.md").read_text(encoding="utf-8"),"personal")

    def test_target_is_explicit(self):
        args = argparse.Namespace(in_place=False,skills_dir=None,agent="workbuddy")
        self.assertEqual(setup.choose_target(args),Path.home()/".workbuddy/skills"/setup.NAME)
        args.agent="claude-code"
        self.assertEqual(setup.choose_target(args),Path.home()/".claude/skills"/setup.NAME)

    def test_opencli_ambiguous(self):
        profiles = "  abc — connected v1.0.28\n  def — connected v1.0.28"
        with patch("collect.opencli_command",return_value=["opencli"]), \
             patch.object(setup.subprocess,"run",return_value=Mock(returncode=0,stdout=profiles)), \
             patch.dict(setup.os.environ,{"OPENCLI_PROFILE":""}):
            self.assertIsNone(setup.connected_profile())
            setup.os.environ["OPENCLI_PROFILE"]="abc"
            self.assertEqual(setup.connected_profile(),"abc")

    def test_query_redirect(self):
        keyword = "耳机/ANC #1 & 2?"
        for site in local.HOME:
            search = urlsplit(local.search_url(site,keyword))
            self.assertTrue(local.matches_search(search,site,keyword))
            self.assertFalse(local.matches_search(search,site,"其他主题"))
            self.assertFalse(local.matches_search(urlsplit(local.HOME[site]),site,keyword))

    def test_auth_and_limits(self):
        page = Mock()
        for status, reason in [(401,"AUTH_REQUIRED"),(403,"SECURITY_BLOCK"),(429,"RATE_LIMITED")]:
            page.goto.return_value.status=status
            self.assertEqual(local.read_page(page,"zhihu","测试",3),reason)
        page.evaluate.assert_not_called()

    def test_login_redirect(self):
        page = Mock(url="https://www.zhihu.com/signin?next=login")
        page.goto.return_value.status=200
        self.assertEqual(local.read_page(page,"zhihu","测试",3),"AUTH_REQUIRED")
        page.evaluate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
