"""No live accounts are used or modified."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "scripts"))
import accounts
import search
from collect import SITES


class AccountTests(unittest.TestCase):
    def test_scope_and_back(self):
        data=accounts.fresh()
        accounts.add(data,"工作号")
        accounts.rename(data,"默认","个人号")
        accounts.select(data,"工作号")
        accounts.select(data,"个人号",["xiaohongshu"])
        self.assertEqual(data["active"],{"xiaohongshu":"个人号","zhihu":"工作号","douyin":"工作号"})
        accounts.select(data,"个人号",["xiaohongshu"])
        accounts.select(data)
        self.assertEqual(set(data["active"].values()),{"工作号"})

    def test_one_off_does_not_change_preference(self):
        data=accounts.fresh()
        accounts.add(data,"临时号")
        groups=search.plan(data,SITES,"临时号")
        self.assertEqual(groups,{"临时号":list(SITES)})
        self.assertEqual(set(data["active"].values()),{"默认"})
        self.assertIsNone(data["previous"])
        with self.assertRaises(ValueError):
            search.plan(data,SITES,"未配置")

    def test_offline_storage_and_boundaries(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(accounts,"state_dir",return_value=Path(temp)):
            data=accounts.initialize("browser")
            accounts.add(data,"个人")
            accounts.add(data,"工作")
            accounts.add(data,"旧配置","test-link")
            self.assertNotIn("test-link",json.dumps(accounts.summary(data)))
            a=accounts.browser_dir(data,"个人")
            b=accounts.browser_dir(data,"工作")
            self.assertNotEqual(a,b)
            self.assertEqual(a.parent,Path(temp))
            accounts.rename(data,"工作","工作二")
            self.assertEqual(b,accounts.browser_dir(data,"工作二"))
            accounts.select(data,"工作二",["zhihu"])
            accounts.save(data)
            self.assertEqual(accounts.initialize("agent"),data)
            with self.assertRaises(ValueError):
                accounts.add(data,"重复","test-link")
            with self.assertRaises(ValueError):
                accounts.add(data,"../攻击")
            data["accounts"]["个人"]["key"]="../outside"
            with self.assertRaises(ValueError):
                accounts.browser_dir(data,"个人")

    def test_group_by_selected_account(self):
        data=accounts.fresh("opencli","example")
        accounts.add(data,"工作号")
        accounts.select(data,"工作号",["douyin","zhihu"])
        self.assertEqual(search.plan(data,SITES),
                         {"默认":["xiaohongshu"],"工作号":["douyin","zhihu"]})

    def test_failure_does_not_retry_with_default(self):
        args=argparse.Namespace(keyword="耳机",limit=3,sample=0)
        with tempfile.TemporaryDirectory() as tmp, patch("search.subprocess.run") as call:
            call.return_value.returncode=1
            result=search.invoke("工作",accounts.record("opencli","isolated"),["douyin"],args,Path(tmp)/"a.json")
            self.assertEqual(call.call_count,1)
            self.assertIn("isolated",call.call_args.args[0])
            self.assertEqual(result["sites"]["douyin"]["status"],"UNAVAILABLE")


if __name__=="__main__":
    unittest.main()
