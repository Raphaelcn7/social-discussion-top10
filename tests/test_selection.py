"""Question-oriented sampling, article support and access controls, all offline."""
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import dual
from rank import markdown, rank, combine
from test_discussion import fake_search


def article(num, count=None):
    return dict(url=f"https://zhuanlan.zhihu.com/p/{num}", title=f"耳机选购 {num}", votes=num, comment_count=count)


ARGS=Namespace(keyword="耳机选购",limit=12,sample=4,comments=16,sampling="expanded")


class Selection(unittest.TestCase):
    def test_denominator_includes_praise_not_post_titles_or_supplements(self):
        from test_discussion import batch
        main=batch({"douyin":1})
        main["items"][0]["sample_comments"]=["请教","真好","真好"]
        extra=batch({"zhihu":1})
        extra["items"][0]["sample_comments"]=["好看"]
        ev=dual.prepare([main],[extra])
        result=dual.analyse(ev,dict(topics={"A":["D01"]},ignore={"夸赞":["C0002","C0003"]},
            needs={"问题":dict(ids=["D01","C0001"],answers={},related=[],angle="a",caveat="b")}))
        self.assertEqual(result["quality"]["primary"]["rate"],50)
        self.assertEqual(result["quality"]["all"]["rate"],33.33)
        self.assertEqual(result["quality"]["by_site"]["douyin"]["asking_posts"],1)
        self.assertIsNone(result["quality"]["by_site"]["xiaohongshu"]["rate"])
        self.assertIn("1/2",dual.render(result))

    def test_relevance_and_intent_before_likes(self):
        rows=[dict(title=t,likes=n) for t,n in [
            ("耳机选购 随手拍",50000),("耳机选购 佩戴不舒服怎么办？",9),
            ("今天的晚饭怎么做？",800),("耳机选购 通勤需要什么功能",25),
            ("耳机选购 佩戴不舒服怎么办！",10),("耳机选购 商家限时福利，扫码领取",10)]]
        result=collect.choose_posts(rows,ARGS.keyword,2)
        self.assertEqual([x["likes"] for x in result],[9,25])
        self.assertEqual(len({x["selection_reason"] for x in result}),2)

    def test_short_query_requires_relevance(self):
        rows=[dict(title="平板选购攻略",comment_count=10),dict(title="耳机入门")]
        self.assertEqual(collect.choose_posts(rows,"耳机",2),rows[1:])

    def test_topic_diversity_keeps_distinct_actionable_posts(self):
        rows=[dict(title=t) for t in ("城市通勤背包配置清单","通勤背包日记分享","通勤时背包肩带调整步骤")]
        result=collect.choose_posts(rows,"城市通勤背包",2)
        self.assertEqual(result,[rows[0],rows[2]])

    def test_generated_and_hands_on_content(self):
        rows=[dict(title="海报设计模型深度评测",excerpt="AI合成素材",comment_count=20),
              dict(title="海报设计 AI生成实测"),dict(title="纸质海报设计步骤")]
        self.assertEqual(collect.choose_posts(rows,"海报设计",3),rows[2:])
        self.assertEqual(collect.choose_posts(rows,"AI海报设计",1),rows[:1])
        self.assertEqual(len(collect.choose_posts([dict(title="相机 AI 对焦选购攻略")],"相机",1)),1)

    def test_article_does_not_use_answer_adapter_or_drop_praise(self):
        cards=[article(1,0),article(2,3),article(3,None)]
        with patch.object(collect,"zhihu_search",return_value=cards), \
             patch.object(collect,"run_cli") as api, \
             patch.object(collect,"opencli_comments",side_effect=[["好看","怎么用","赞"],RuntimeError("EMPTY_RESULT")]) as ui:
            info,items=collect.fetch([],"zhihu",ARGS)
            api.assert_not_called()
            self.assertEqual(ui.call_count,2)
            self.assertEqual(ui.call_args_list[0].args[1],cards[1]["url"])
            self.assertEqual(info["sample_comments"],3)
            self.assertEqual(len(items),3)
            self.assertIn("EMPTY_RESULT", info["comment_checks"].values())
            self.assertIn("好看",[c["text"] for i in items for c in i.get("sample_comments",[])])

    def test_missing_count_is_allowed_zero_is_skipped(self):
        answer=dict(fake_search("zhihu",1)[0],title="耳机选购 如何入门")
        with patch.object(collect,"zhihu_search",return_value=[article(1,0),answer]), \
             patch.object(collect,"run_cli",return_value=[{"content":"价格呢"}]) as api, \
             patch.object(collect,"opencli_comments") as ui:
            info,items=collect.fetch([],"zhihu",ARGS)
            ui.assert_not_called()
            api.assert_called_once()
            self.assertEqual(info["sample_comments"],1)
            self.assertEqual(info["comment_candidates"],1)

    def test_halt_after_restriction_and_keep_cards(self):
        cards=[article(1,3),article(2,10),article(3,20)]
        for reason in ("AUTH_REQUIRED","SECURITY_BLOCK","RATE_LIMITED","ACCESS_DENIED"):
            with patch.object(collect,"zhihu_search",return_value=cards), \
                 patch.object(collect,"opencli_comments",side_effect=RuntimeError(reason)) as ui:
                info,items=collect.fetch([],"zhihu",ARGS)
                ui.assert_called_once()
                self.assertEqual(info["status"],"OK")
                self.assertEqual(len(items),3)
                self.assertIn(reason,info["detail_errors"][0])

    def test_closed_vs_not_visible_are_not_login_failures(self):
        cards=[article(1,4),article(2,5)]
        with patch.object(collect,"zhihu_search",return_value=cards), \
             patch.object(collect,"opencli_comments",side_effect=[RuntimeError("COMMENTS_CLOSED"),[]]):
            info,items=collect.fetch([],"zhihu",ARGS)
        report=combine([dict(time="2026-01-01T00:00:00+08:00",keyword="耳机选购",sites={"zhihu":info},items=items)])
        text=markdown(rank(report,{"topics":{"选购":["Z01","Z02"]}}))
        self.assertIn("评论已关闭",text)
        self.assertIn("评论正文不可见",text)
        self.assertNotIn("需登录",text)


if __name__=="__main__":
    unittest.main()
