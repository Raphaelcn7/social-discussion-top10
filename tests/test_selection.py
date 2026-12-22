"""Question-oriented sampling, article support and access controls, all offline."""
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch
from unittest.mock import Mock
import json
import tempfile
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import dual
import sampling
import search
import local_browser
from rank import markdown, rank, combine
from test_discussion import fake_search


def article(num, count=None):
    return dict(url=f"https://zhuanlan.zhihu.com/p/{num}", title=f"耳机选购 {num}", votes=num, comment_count=count)


ARGS=Namespace(keyword="耳机选购",limit=12,sample=4,comments=16,sampling="expanded")


class Selection(unittest.TestCase):
    def test_content_words_required_even_with_known_counts(self):
        rows=[dict(title="咖啡机怎么选",comment_count=200,site="zhihu"),
              dict(title="耳机选购的预算",site="zhihu")]
        self.assertEqual(collect.choose_posts(rows,"耳机怎么选",4),rows[1:])

    def test_zhihu_prefers_concrete_problem_over_popular_promo(self):
        rows=[dict(title="耳机选购全攻略，扫码领取",comment_count=500,site="zhihu"),
              dict(title="耳机选购预算有限怎么选？",url="https://www.zhihu.com/question/4/answer/8",site="zhihu")]
        self.assertEqual(collect.choose_posts(rows,"耳机选购",1),rows[1:])

    def test_reserving_slots_preserves_relevance(self):
        cards=[dict(article(11),title="地铁降噪耳机耳压大怎么办？"),
               dict(article(12,50),title="地铁站周边有什么好吃的？")]
        posts=collect.normalize("zhihu",cards)
        args=Namespace(sample=4,comments=16,keyword="地铁降噪耳机",reserve_zhihu=True)
        read=Mock(return_value=[])
        collect.sample_threads("zhihu",posts,args,read)
        self.assertEqual(read.call_args.args[0]["url"],cards[0]["url"])

    def test_topic_evidence_split_between_title_and_excerpt(self):
        rows=[dict(article(21),title="如何选择通勤耳机？耳机指南"),
              dict(article(22,12),title="骑车耳机选购指南",excerpt="上班通勤的预算和需求"),
              dict(article(23,900),title="耳机广告，扫码领取")]
        posts=collect.normalize("zhihu",rows)
        result=collect.choose_posts(posts,"通勤耳机怎么选",1)
        self.assertEqual(result[0]["url"],rows[1]["url"])

    def test_douyin_single_miss_keeps_budget_and_reports_attempts(self):
        rows=collect.normalize("douyin",fake_search("douyin",6))
        args=Namespace(keyword="主题",sample=4,comments=16)
        for miss in ([],RuntimeError("EMPTY_RESULT"),RuntimeError("COMMENTS_CLOSED")):
            read=Mock(side_effect=[["分享"],miss,["怎么买"],["很好"]])
            result=collect.sample_threads("douyin",rows,args,read)
            self.assertEqual(len(result["comment_checks"]),4)
            self.assertEqual(read.call_count,4)
            self.assertEqual(len({c.args[0]["url"] for c in read.call_args_list}),4)
            self.assertNotIn("detail_stop",result)

    def test_douyin_stops_on_uncertain_or_blocked_page(self):
        for code in ["RATE_LIMITED","AUTH_REQUIRED","ACCESS_DENIED","SECURITY_BLOCK","TIMEOUT","UNAVAILABLE","REPEATED_NOT_VISIBLE"]:
            rows=collect.normalize("douyin",fake_search("douyin",5))
            read=Mock(side_effect=[[],[] if code=="REPEATED_NOT_VISIBLE" else RuntimeError(code)])
            info=collect.sample_threads("douyin",rows,Namespace(keyword="主题",sample=4,comments=16),read)
            self.assertEqual(read.call_count,2)
            self.assertEqual(info["detail_stop"],code)
            self.assertEqual(sum("selection_reason" in row for row in rows),2)

    def test_zhihu_miss_streak_includes_main_query(self):
        posts=collect.normalize("zhihu",fake_search("zhihu",3))
        args=Namespace(keyword="主题",comments=16,sample=3,previous_blank=True)
        read=Mock(return_value=[])
        info=collect.sample_threads("zhihu",posts,args,read)
        read.assert_called_once()
        self.assertEqual(info["detail_stop"],"REPEATED_NOT_VISIBLE")

    def test_only_confirmed_empty_search_can_trigger_fallback(self):
        from test_discussion import batch
        first,second=batch({"zhihu":0}),batch({"zhihu":1})
        second["keyword"]="耳机怎么选"
        a=Namespace(**vars(ARGS),zhihu_related=second["keyword"],account=None)
        data=dict(active={"zhihu":"a"},accounts={"a":dict(kind="opencli")})
        hist=sampling.History("test")
        with tempfile.TemporaryDirectory() as tmp,patch.object(search,"invoke",return_value=second) as invoke:
            for code in ("AUTH_REQUIRED","ACCESS_DENIED","SECURITY_BLOCK","PAGE_NOT_READY","NO_VALID_CARDS","RATE_LIMITED","UNAVAILABLE"):
                first["sites"]["zhihu"]["status"]=code
                self.assertIsNone(search.supplement(first,data,a,hist,hist,Path(tmp)))
                invoke.assert_not_called()
            first["sites"]["zhihu"]["status"]="EMPTY_RESULT"
            search.supplement(first,data,a,hist,hist,Path(tmp))
            invoke.assert_called_once()
            self.assertEqual(invoke.call_args.args[3].sample,4)

    def test_supplement_failure_is_disclosed_without_altering_primary(self):
        from test_discussion import batch
        main,extra=batch({"douyin":1}),batch({"zhihu":0})
        extra["sites"]["zhihu"]["status"]="ACCESS_DENIED"
        extra["keyword"]="补充词"
        ev=dual.prepare([main],[extra])
        labels=dict(topics={"主题":["D01"]},ignore={"记录":["D01"]},needs={})
        output=dual.analyse(ev,labels)
        self.assertEqual(output["quality"]["primary"]["comments"],0)
        self.assertEqual(output["supplements"][0]["checks"]["zhihu"]["status"],"ACCESS_DENIED")
        self.assertIn("访问受限",dual.render(output))

    def test_checked_empty_history_skips_legacy_posts(self):
        from test_discussion import batch
        b=batch({"douyin":3})
        b["sites"]["douyin"]["detail_errors"]=["D01 comments NOT_VISIBLE","D02 comments RATE_LIMITED"]
        with tempfile.TemporaryDirectory() as tmp:
            hist=sampling.History("test",Path(tmp))
            hist.annotate(b)
            hist.save()
            hist=sampling.History("test",Path(tmp))
            self.assertEqual(sampling.prefer_new(b["items"],hist.recent()),b["items"][1:])
            hist.now += sampling.DAY
            self.assertFalse(hist.recent())

    def test_browser_handles_single_blank_and_missing_permission(self):
        page=Mock()
        page.goto.return_value.status=200
        page.evaluate.side_effect=[[],[],["问题"],"ACCESS_DENIED"]
        args=Namespace(keyword="主题",sample=4,comments=16,recent=set())
        cards=fake_search("douyin",5)
        result=local_browser.read_details(page,"douyin",cards,args,ValueError)
        self.assertEqual(page.goto.call_count,3)
        self.assertEqual(result["detail_stop"],"ACCESS_DENIED")
        self.assertEqual(sum(len(r.get("comments",[])) for r in cards),1)

    def test_zhihu_conditional_query_budget_and_separation(self):
        from test_discussion import batch
        extra=batch({"zhihu":1})
        extra["keyword"]="耳机怎么选"
        extra["items"][0]["url"]="https://zhuanlan.zhihu.com/p/600"
        extra["items"][0]["sample_comments"]=["求推荐"]
        a=Namespace(**vars(ARGS),zhihu_related=extra["keyword"],account=None,reserve_zhihu=True)
        data=dict(active={"zhihu":"a"},accounts={"a":dict(kind="opencli")})
        hist=sampling.History(a.keyword)
        prev=sampling.History(extra["keyword"])
        with tempfile.TemporaryDirectory() as tmp,patch.object(search,"invoke",return_value=extra) as invoke:
            for known in (0,1,2,3,4):
                cards=[article(i,3 if i<=known else None) for i in range(1,7)]
                with patch.object(collect,"zhihu_search",return_value=cards),patch.object(collect,"opencli_comments",return_value=["赞"]):
                    info,posts=collect.fetch([],"zhihu",a)
                primary=dict(time=extra["time"],keyword=a.keyword,sites={"zhihu":info},items=posts)
                res=search.supplement(primary,data,a,hist,prev,Path(tmp))
                if known==4:
                    self.assertIsNone(res)
                    invoke.assert_not_called()
                    continue
                invoke.assert_called_once()
                params=invoke.call_args.args[3]
                self.assertEqual(params.sample+len(info["comment_checks"]),4)
                self.assertEqual(params.keyword,extra["keyword"])
                self.assertEqual(params.sampling,"light")
                blocked=set(json.loads(params.recent_file.read_text()))
                self.assertFalse(sampling.prefer_new(posts,blocked))
                joined=dual.prepare([primary],[res])
                self.assertEqual(len(joined["report"]["items"]),6)
                self.assertEqual(sum(c["extra"] for c in joined["comments"]),1)
                invoke.reset_mock()
                for code in ("AUTH_OR_ACCESS","RATE_LIMITED","SECURITY_BLOCK","UNAVAILABLE"):
                    info["detail_stop"]=code
                    self.assertIsNone(search.supplement(primary,data,a,hist,prev,Path(tmp)))
                    invoke.assert_not_called()
                info.pop("detail_stop")
                a.zhihu_related=None
                self.assertIsNone(search.supplement(primary,data,a,hist,prev,Path(tmp)))
                invoke.assert_not_called()
                a.zhihu_related=extra["keyword"]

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
