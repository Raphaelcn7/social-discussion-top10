"""Offline checks for the social-discussion-top10 skill. No live requests."""
import argparse
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
from import_cards import convert
from rank import combine, rank, markdown, weights


def fake_search(site, n):
    urls = {
        "xiaohongshu": "https://www.xiaohongshu.com/search_result/%024d?xsec_token=TEMP",
        "douyin": "https://www.douyin.com/video/%d",
        "zhihu": "https://www.zhihu.com/question/%d/answer/100",
    }
    return [{"url": urls[site] % i, "title": f"主题 {i}", "likes": i, "votes": i}
            for i in range(1, n + 1)]


def batch(sizes):
    rows, states = [], {}
    for site, n in sizes.items():
        items = collect.normalize(site, fake_search(site, n))
        for row in items:
            row.pop("_raw")
        rows.extend(items)
        states[site] = dict(status="OK" if n else "AUTH_REQUIRED", returned=n,
                            unique=n, excerpts=0, sample_comments=0)
    return dict(sites=states, items=rows, keyword="test", time="2026-01-01T10:00:00+08:00")


class DiscussionTests(unittest.TestCase):
    def test_browser_import(self):
        sample = {"keyword":"耳机", "time":"2026-01-01T01:00:00Z",
                  "sites":{"xiaohongshu":fake_search("xiaohongshu", 2),
                           "douyin":"AUTH_REQUIRED","zhihu":fake_search("zhihu", 1)}}
        data = convert(sample)
        self.assertNotIn("xsec_token", json.dumps(data))
        self.assertEqual(data["time"],"2026-01-01T09:00:00+08:00")
        self.assertEqual(data["sites"]["douyin"]["status"],"AUTH_REQUIRED")
        output = rank(combine([data]), {"topics":{"耳机":["X01","Z01","X02"]}})
        self.assertEqual(output["top"][0]["score"],100)
        self.assertIn("依据站内搜索页", markdown(output))
        self.assertEqual(len(output["top"][0]["sources"]),2)

    def test_wrong_site_and_time_rejected(self):
        fields = dict(keyword="耳机",time="2026-01-01T00:00:00+08:00")
        with self.assertRaises(ValueError):
            convert(dict(fields, sites={"douyin":fake_search("zhihu",1)}))
        with self.assertRaises(ValueError):
            convert(dict(fields, time="2026-01-01", sites={"douyin":[]}))

    def test_adapter_exit_codes(self):
        for code, expected in [(66,"EMPTY_RESULT"),(69,"BRIDGE_OFFLINE"),(77,"AUTH_REQUIRED")]:
            result = argparse.Namespace(returncode=code,stderr="",stdout="")
            with patch.object(collect.subprocess,"run", return_value=result):
                with self.assertRaisesRegex(RuntimeError, expected):
                    collect.run_cli(["opencli"],"douyin","search","耳机")

    def test_units_and_unknown(self):
        for raw, expected in [("1.2万+", 12000), ("３，２４３", 3243), ("0.12亿",12000000),
                              ("1.2k",1200), ("赞",None), ("54分钟前",None), (None,None)]:
            self.assertEqual(collect.count(raw), expected)

    def test_only_real_results(self):
        rows = fake_search("xiaohongshu", 1)
        rows += [dict(rows[0], url=rows[0]["url"].replace("search_result","explore"), likes="1.5万"),
                 dict(rows[0], url="https://www.xiaohongshu.com.fake.example/note/1")]
        items = collect.normalize("xiaohongshu", rows)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["likes"], 15000)
        self.assertNotIn("?", items[0]["url"])
        zh = fake_search("zhihu", 1)
        zh += [dict(zh[0],url=zh[0]["url"]+"2",votes=100)]
        results = collect.normalize("zhihu", zh)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["likes"], 100)

    def test_douyin_empty_fields(self):
        rows = [dict(url="https://www.douyin.com/video/1", desc="视频文案", comments=0, likes=0)]
        row = collect.normalize("douyin",rows)[0]
        self.assertIsNone(row["likes"])
        self.assertNotIn("comment_count", row)
        self.assertEqual(row["title"],"视频文案")

    def test_detail_failure_keeps_search_and_removes_temporary_fields(self):
        args = argparse.Namespace(keyword="x", limit=5, sample=2, comments=1)
        with patch.object(collect, "run_cli", side_effect=[fake_search("xiaohongshu", 3),
                                                           RuntimeError("SECURITY_BLOCK")]) as run:
            info, rows = collect.fetch([], "xiaohongshu", args)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(len(rows),3)
        self.assertIn("SECURITY_BLOCK", info["detail_errors"][0])
        self.assertNotIn("TEMP",json.dumps(rows))

    def test_merge_failed_sites_only(self):
        a = batch({"xiaohongshu": 2, "zhihu": 0, "douyin": 0})
        b = batch({"zhihu": 3, "douyin": 2})
        data = combine([a,b])
        self.assertEqual(len(data["items"]),7)
        self.assertEqual(data["sites"]["douyin"]["status"],"OK")
        with self.assertRaises(ValueError):
            combine([a,b,b])
        with self.assertRaises(ValueError):
            combine([a,dict(b,keyword="unrelated")])
        with self.assertRaises(ValueError):
            combine([a,dict(b,time="2026-01-02T12:00:00+08:00")])

    def test_retry_generic_douyin_failure_only(self):
        args = argparse.Namespace(keyword="x", limit=3, sample=0, comments=0)
        with patch.object(collect.time, "sleep") as pause:
            for reason in ("AUTH_REQUIRED","SECURITY_BLOCK","RATE_LIMITED"):
                with patch.object(collect, "run_cli", side_effect=RuntimeError(reason)) as run:
                    self.assertEqual(collect.fetch([], "douyin", args)[0]["status"],reason)
                    self.assertEqual(run.call_count,1)
            pause.assert_not_called()
            with patch.object(collect, "run_cli", side_effect=[RuntimeError("CLI_ERROR_1"),fake_search("douyin",3)]):
                info, rows = collect.fetch([], "douyin",args)
                self.assertTrue(info["retried"])
                self.assertEqual(len(rows),3)
                pause.assert_called_once_with(10)

    def test_notes_match_topic(self):
        data = batch({"douyin":1})
        topics = {"一级":["D01"]}
        with self.assertRaises(ValueError):
            rank(data,{"topics":topics,"notes":{"二级":"未关联"}})
        text = markdown(rank(data,{"topics":topics,"notes":{"一级":"讨论摘要"}}))
        self.assertIn("讨论摘要",text)
        self.assertNotIn("话题前十",text)

    def test_missing_unknown_and_repeated_ids(self):
        data = batch({"douyin":2})
        for keys in [["D01"],["D01","D01","D02"],["D01","D02","Z03"]]:
            with self.assertRaises(ValueError):
                rank(data,{"topics":{"topic":keys}})

    def test_tied_counts_and_sparse_platforms(self):
        values = weights([dict(id="a",likes=20),dict(id="b",likes=20),dict(id="c",likes=None)])
        self.assertEqual(values["a"],values["b"])
        self.assertLess(values["c"],values["b"])
        self.assertAlmostEqual(sum(values.values()),0.3)
        data = batch({"douyin":1,"zhihu":10})
        data["items"][0]["likes"] = 10**8
        topics = {"单条爆款":["D01"], "重复讨论":[f"Z{i:02d}" for i in range(1,11)]}
        output = rank(data,{"topics":topics})
        self.assertEqual(output["top"][0]["topic"],"重复讨论")
        self.assertEqual(output["top"][0]["score"],90.91)

    def test_12_topics_3_platforms_keep_10(self):
        data = batch({s:12 for s in collect.SITES})
        labels = {"topics":{f"topic {i}":[f"{p}{i:02d}" for p in "XDZ"] for i in range(1,13)}}
        out = rank(combine([data]),labels)
        self.assertEqual([t["topic"] for t in out["top"]],[f"topic {i}" for i in range(1,11)])
        self.assertTrue(all(len(t["sources"])==3 for t in out["top"]))
        self.assertLess(sum(t["score"] for t in out["top"]),100)
        self.assertIn("小红书、抖音、知乎",markdown(out))
        for row in data["items"]:
            if row["site"]=="douyin":
                row["likes"]*=10000
        self.assertEqual([t["score"] for t in out["top"]],
                         [t["score"] for t in rank(data,labels)["top"]])

    def test_no_results(self):
        data = batch({"douyin":0, "zhihu":0,"xiaohongshu":0})
        self.assertIn("本次不排名",markdown(rank(data,{"topics":{}})))
        data = batch({"douyin":1})
        self.assertEqual(rank(data,{"topics":{},"exclude":{"D01":"无关"}})["top"],[])


if __name__ == "__main__":
    unittest.main()
