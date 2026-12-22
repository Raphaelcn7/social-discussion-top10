"""No network, external sessions or account files."""
import argparse
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import dual
import sampling
import visible
import compare
from test_discussion import batch, fake_search


def data():
    d = batch({"douyin":2})
    d["items"][0]["sample_comments"] = [{"text":"ABC 怎么用？"}]
    return d


class SamplingTests(unittest.TestCase):
    def test_modes_and_explicit_limits(self):
        parser = argparse.ArgumentParser()
        sampling.add_options(parser)
        for level, pair in [("light",(2,8)),("standard",(3,12)),("expanded",(4,16))]:
            args = sampling.resolve(parser.parse_args(["--sampling",level]))
            self.assertEqual((args.sample,args.comments),pair)
        args = sampling.resolve(parser.parse_args(["--sample","0","--comments","0"]))
        self.assertEqual((args.sample,args.comments),(0,0))

    def test_history_private_persistent_and_post_scoped(self):
        with tempfile.TemporaryDirectory() as folder:
            hist = sampling.History("test",Path(folder))
            d = data()
            hist.annotate(d)
            hist.save()
            saved = hist.path.read_text("utf8")
            for token in ("ABC","test","douyin","/video/"):
                self.assertNotIn(token,saved)
            later = sampling.History("test",Path(folder))
            self.assertEqual(len(sampling.prefer_new(d["items"],later.recent())),1)
            repeated = data()
            repeated["items"][0]["sample_comments"]=[{"text":"ＡＢＣ怎么用?"}]
            repeated["items"][1]["sample_comments"]=[{"text":"ABC怎么用?"}]
            later.annotate(repeated)
            site=repeated["sites"]["douyin"]
            self.assertEqual((site["new_texts"],site["repeat_texts"]),(1,1))
            ev=dual.prepare([repeated])
            self.assertEqual([r["seen_before"] for r in ev["comments"]],[True,False])
            self.assertFalse(sampling.History("other",Path(folder)).recent())

    def test_expiration_and_legacy_import(self):
        from datetime import datetime
        d=data()
        epoch=int(datetime.fromisoformat(d["time"]).timestamp())
        with patch.object(sampling.time,"time",return_value=epoch+100):
            hist=sampling.History("test")
            d["items"][0]["sample_comments"]=["旧文本"]
            hist.seed(dual.prepare([d]))
            hist.seed(d)
            self.assertEqual(len(hist.comments),1)
            self.assertEqual(len(hist.recent()),1)
            hist.now+=sampling.DAY
            self.assertFalse(hist.recent())
            with self.assertRaises(ValueError):
                hist.seed(dict(d,keyword="other"))
        with patch.object(sampling.time,"time",return_value=epoch+31*sampling.DAY):
            hist=sampling.History("test")
            hist.seed(d)
            self.assertFalse(hist.comments)

    def test_recent_not_refetched_but_kept_in_rank(self):
        cards=fake_search("douyin",2)
        prior=sampling.post_key(data()["items"][0])
        args=argparse.Namespace(keyword="主题",limit=3,sample=3,comments=12,recent={prior})
        with patch.object(collect,"run_cli",return_value=cards), \
             patch.object(collect,"opencli_comments",return_value=["评论"]) as call:
            status,posts=collect.fetch([],"douyin",args)
            self.assertEqual(len(posts),2)
            self.assertEqual(status["recent_skipped"],1)
            call.assert_called_once_with([],cards[0]["url"],12)

    def test_zhihu_on_guard_no_fallback(self):
        args=argparse.Namespace(keyword="主题",limit=3,sample=3,comments=12)
        with patch.object(collect,"run_cli") as api, \
             patch.object(collect,"zhihu_search",side_effect=RuntimeError("ACCESS_DENIED")) as page:
            status,posts=collect.fetch([],"zhihu",args)
            self.assertEqual(status["status"],"ACCESS_DENIED")
            page.assert_called_once()
            api.assert_not_called()

    def test_zhihu_cards_survive_comments_auth_failure(self):
        args=argparse.Namespace(keyword="主题",limit=3,sample=3,comments=12)
        cards=[dict(c,comment_count="2",excerpt="片段") for c in fake_search("zhihu",2)]
        with patch.object(collect,"run_cli",side_effect=RuntimeError("AUTH_REQUIRED")) as api, \
             patch.object(collect,"zhihu_search",return_value=cards):
            status,posts=collect.fetch([],"zhihu",args)
            self.assertEqual((status["status"],len(posts)),("OK",2))
            self.assertTrue(status["detail_errors"][0].endswith("AUTH_OR_ACCESS"))
            api.assert_called_once()
            self.assertEqual(api.call_args.args[2],"answer-comments")

    def test_delayed_read_uses_one_navigation(self):
        from types import SimpleNamespace
        with patch.object(visible.time, "sleep"),patch.object(visible.subprocess,"run") as call:
            call.side_effect = [SimpleNamespace(returncode=0,stdout=s) for s in ("","[]",'["ok"]',"")]
            self.assertEqual(visible.opencli_comments([], "https://www.douyin.com/video/1", 4),["ok"])
            self.assertEqual([c.args[0][2] for c in call.call_args_list],["open","eval","eval","close"])

    def test_compare_new_question_vs_new_topic(self):
        first=data()
        second=data()
        second["time"]="2026-01-02T10:00:00+08:00"
        second["items"][1]["sample_comments"]=["怎样操作","适用型号"]
        def group(*ids):
            return dict(ids=list(ids),angle="示例",caveat="暂缺",answers={},related=[])
        base=dict(topics={"A":["D01","D02"]},ignore={"教程":["D01","D02"]})
        a=dual.prepare([first]), dict(base,needs={"使用":group("C0001")})
        b=dual.prepare([second]), dict(base,needs={"操作":group("C0001","C0002"),"适配":group("C0003")})
        with self.assertRaises(ValueError):
            compare.compare([a,b])
        with self.assertRaises(ValueError):
            compare.compare([b,a])
        report=compare.compare([a,b],{"操作":"使用"})
        self.assertEqual(report["rounds"][1]["first_topics"],["适配"])
        self.assertEqual(report["rounds"][1]["repeated"],1)
        self.assertEqual(report["topics"][0]["added_by_round"],[1,1])
        self.assertEqual(report["distinct_questions"],3)
        self.assertEqual(report["unique_texts"],3)
        self.assertIn("适配",compare.render(report))

    def test_same_zhihu_question_different_answers(self):
        d=batch({"zhihu":1})
        e=batch({"zhihu":1})
        e["time"]="2026-01-02T10:00:00+08:00"
        e["items"][0]["url"]+="3"
        for case in (d,e):
            case["items"][0]["sample_comments"]=["提问"]
        labels=dict(topics={"A":["Z01"]},ignore={},
                    needs={"问题":dict(ids=["Z01","C0001"],angle="a",caveat="b",answers={},related=[])})
        report=compare.compare([(dual.prepare([r]),labels) for r in (d,e)])
        self.assertEqual(report["distinct_questions"],3)
        self.assertEqual(report["topics"][0]["post_count"],1)
        self.assertEqual(report["topics"][0]["comment_count"],2)


if __name__=="__main__":
    unittest.main()
