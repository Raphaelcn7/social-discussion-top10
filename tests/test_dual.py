"""Offline fixtures only. Exercise both connectors without using real accounts."""
from argparse import Namespace
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import dual
import visible
from import_cards import convert
from test_discussion import batch, fake_search


def example():
    a = batch({"douyin": 2, "zhihu": 1})
    a["items"][0]["sample_comments"] = ["求用法", "求用法", "好"]
    a["items"][1]["sample_comments"] = ["怎么用"]
    labels = dict(topics={"用法": ["D01", "D02", "Z01"]}, needs={
        "用法": dict(ids=["C0001", "C0003"], angle="给出步骤", caveat="未读全文", answers={}, related=["D01"])},
        ignore={"夸赞": ["C0002"], "非求助": ["D01", "D02", "Z01"]})
    return dual.prepare([a]), labels


class DualTests(unittest.TestCase):
    def test_counts_and_scoring_are_independent(self):
        data, labels = example()
        report = dual.analyse(data, labels)
        self.assertEqual(report["top"], dual.rank(data["report"], labels)["top"])
        self.assertEqual(report["coverage"]["douyin"], dict(raw=4, unique=3, posts=2, extra=0))
        self.assertEqual(report["demands"][0]["count"], 2)
        self.assertIsNone(report["demands"][0]["askers"])
        self.assertEqual(report["opportunities"][0]["priority"], "优先核实")
        self.assertNotIn("求用法", json.dumps(report, ensure_ascii=False))
        for word in ("内容热度榜", "用户需求榜", "选题机会", "未知", "未取得评论"):
            self.assertIn(word, dual.render(report))

    def test_reject_bad_evidence(self):
        data, labels = example()
        for ids in (["C0001"], ["C0001", "C0003", "X02"], ["C0001", "C0003", "C0002"]):
            copy = deepcopy(labels)
            copy["needs"]["用法"]["ids"] = ids
            with self.assertRaises(ValueError):
                dual.analyse(data, copy)
        labels["needs"]["用法"]["answers"] = {"Z01": "未读到却算解答"}
        with self.assertRaises(ValueError):
            dual.analyse(data, labels)

    def test_real_questions_and_coverage(self):
        data, labels = example()
        labels["ignore"]["非求助"].remove("Z01")
        labels["needs"]["用法"]["ids"].append("Z01")
        labels["needs"]["用法"]["answers"] = {"Z01": "有分步说明"}
        data["posts"]["Z01"]["excerpt"] = "分步说明"
        result = dual.analyse(data, labels)
        self.assertEqual(result["post_questions"], 1)
        self.assertEqual(result["opportunities"][0]["priority"], "可做差异化")

    def test_private_actor_counts_and_repeats(self):
        cards = fake_search("douyin", 2)
        for card in cards:
            card["comments"] = [{"text":"怎么做 @某人", "userId":"PRIVATE", "author":"nickname"},
                                {"text":"怎么做 @某人", "userId":"SECOND", "is_reply": True}]
        primary = convert(dict(keyword="test", time="2026-01-01T10:00:00+08:00", sites={"douyin":cards}))
        for word in ("PRIVATE", "SECOND", "nickname", "某人"):
            self.assertNotIn(word, json.dumps(primary, ensure_ascii=False))
        data = dual.prepare([primary])
        self.assertTrue(data["comments"][1]["reply"])
        labels = dict(topics={"A":["D01","D02"]}, ignore={"标题":["D01","D02"]},
                      needs={"B":dict(ids=[c["id"] for c in data["comments"]], angle="a", caveat="b",
                                      answers={},related=[])})
        result = dual.analyse(data, labels)["demands"][0]
        self.assertEqual((result["mentions"], result["count"], result["askers"]), (4,2,2))

    def test_secondary_comments_separate(self):
        data = batch({"douyin": 1})
        data["items"][0]["sample_comments"] = ["同问"]
        extra = batch({"douyin": 2})
        extra["keyword"] = "另一条查询"
        for row in extra["items"]:
            row["sample_comments"] = ["同问"]
        result = dual.prepare([data], [extra])
        self.assertEqual(len(result["report"]["items"]), 1)
        self.assertEqual(len(result["comments"]), 2)
        extra["time"] = "2026-01-02T10:00:00+08:00"
        with self.assertRaises(ValueError):
            dual.prepare([data], [extra])

    def test_no_evidence_no_rank(self):
        data = dual.prepare([batch({"zhihu":0})])
        result = dual.analyse(data, dict(topics={}, needs={}, ignore={}))
        self.assertFalse(result["opportunities"])
        self.assertIn("暂不排名", dual.render(result))

    def test_first_ten_and_no_single_post_gap(self):
        data = dual.prepare([batch({"zhihu":12})])
        ids = list(data["posts"])
        needs = {pid:dict(ids=[pid], angle="a", caveat="b", related=[], answers={}) for pid in ids}
        result = dual.analyse(data, dict(topics={"A":ids}, needs=needs, ignore={}))
        self.assertEqual(len(result["demands"]), 10)
        self.assertFalse(result["opportunities"])

    def test_sampling_and_halt(self):
        rows = fake_search("douyin",3)
        rows[-1]["title"] = "无关"
        rows[0]["title"] = "设备安装"
        args = Namespace(keyword="设备安装",sample=2,comments=3,limit=3)
        with patch.object(collect, "run_cli", return_value=rows), \
             patch.object(collect, "opencli_comments", side_effect=RuntimeError("RATE_LIMITED")) as call:
            info, cards = collect.fetch([], "douyin",args)
            call.assert_called_once_with([],rows[0]["url"],3)
            self.assertEqual(len(cards),3)
            self.assertIn("RATE_LIMITED",info["detail_errors"][0])

    def test_owned_tab_closed_when_blocked(self):
        with patch.object(visible.time, "sleep"), patch.object(visible.subprocess,"run") as call:
            call.return_value = Namespace(returncode=0,stdout="SECURITY_BLOCK")
            with self.assertRaisesRegex(RuntimeError,"SECURITY_BLOCK"):
                visible.opencli_comments([], "https://www.douyin.com/video/1", 4)
            self.assertEqual(call.call_count,3)
            self.assertEqual(call.call_args.args[0][-1], "close")

    def test_realistic_fields_never_emit_actor_names_or_signatures(self):
        args = Namespace(keyword="主题",sample=1,comments=2,limit=1)
        comments = [{"text":"求步骤", "author":"user-name", "userId":"actual-identifier"},
                    {"text":"可以吗", "userId":"actual-identifier", "reply_to":"nickname"}]
        with patch.object(collect, "run_cli", side_effect=[fake_search("xiaohongshu",3),
                    [{"field":"content","value":"参见 https://example.invalid/?s=tmp"}],comments]):
            info, items = collect.fetch([], "xiaohongshu",args)
        self.assertEqual(len(items),1)
        self.assertEqual(info["sample_comments"],2)
        a,b = items[0]["sample_comments"]
        self.assertEqual(a["actor"], b["actor"])
        self.assertTrue(b["reply"])
        for field in ("user-name","nickname","actual-identifier","example.invalid","TEMP"):
            self.assertNotIn(field,json.dumps(items))

    def test_concentration_and_breadth(self):
        a = batch({"douyin": 4})
        for row, texts in zip(a["items"], [["a","b","c","d"],["e","f"],["g","h"],["i","j"]]):
            row["sample_comments"] = texts
        data = dual.prepare([a])
        ids = list(data["posts"])
        def signal(*nums):
            return dict(ids=[f"C{n:04d}" for n in nums],answers={},related=[],angle="a",caveat="b")
        groups = {"A":signal(1,2,3,4,5),"B":signal(6,7,8,9,10)}
        result = dual.analyse(data,dict(topics={"A":ids},ignore={"标题":ids},needs=groups))
        self.assertEqual([d["topic"] for d in result["demands"]],["B","A"])
        self.assertEqual([d["priority"] for d in result["opportunities"]],["优先核实","需扩样"])


if __name__ == "__main__":
    unittest.main()
