"""Local DOM smoke test. Intercept every request and use synthetic pages."""
import sys
import tempfile
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import local_browser as local
import accounts
from playwright.sync_api import sync_playwright
from collect import normalize
from visible import ZH_SEARCH

COMMENTS = {
    "xiaohongshu": '<div class="comments-container"><div class="parent-comment"><div class="comment-item"><span class="content"><span class="note-text">怎么用</span></span></div></div></div>',
    "douyin": '<div data-e2e="comment-item"><div data-e2e="comment-level-1">怎么用</div></div>',
    "zhihu": '<div class="AnswerItem"><a href="/question/1/answer/2">回答</a><div class="Comments-container"><div class="CommentItem-content">怎么用</div></div></div>',
}

CARDS = {
    "xiaohongshu": '<section class="note-item"><a href="/explore/123456789abcdef012345678?tmp=secret">'
                   '<span class="title">地铁降噪</span></a><span class="like-count">1.2万</span></section>',
    "douyin": '<ul data-e2e="scroll-list"><li><a href="/video/123"><span data-e2e="video-desc">地铁降噪</span>'
              '</a><span data-e2e="video-like-count">1.2万</span></li></ul>',
    "zhihu": '<div class="SearchResult-Card"><h2><a href="/question/1/answer/2">地铁降噪</a></h2>'
             '<button class="VoteButton--up">赞同 1.2 万</button></div>',
}


def run():
    channel = (local.state_dir() / "channel").read_text(encoding="ascii").strip()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel, chromium_sandbox=True)
        try:
            for site, body in CARDS.items():
                page = browser.new_page()
                page.route("**/*", lambda route: route.fulfill(content_type="text/html; charset=utf-8",body=body))
                rows = local.read_page(page,site,"耳机 & ANC",1)
                card = normalize(site,rows)[0]
                assert card["likes"]==12000 and card["title"]=="地铁降噪" and "secret" not in str(card)
                if site=="zhihu":
                    opts = dict(keyword="耳机 & ANC",limit=3)
                    assert page.evaluate(ZH_SEARCH,opts)[0]["title"]=="地铁降噪"
                    assert page.evaluate(ZH_SEARCH,dict(opts,keyword="不同查询"))=="UNAVAILABLE"
                    page.set_content(body.replace("/question/1/answer/2","https://zhuanlan.zhihu.com/p/43")
                                     .replace("</h2>",'</h2><button>\ue011\n 15 条评论</button>'))
                    assert page.evaluate(ZH_SEARCH,opts)[0]["comment_count"]=="15"
                    for content,code in [("请先登录","AUTH_REQUIRED"),("访问受限","ACCESS_DENIED"),
                                         ("请求频繁","RATE_LIMITED"),("安全验证","SECURITY_BLOCK")]:
                        page.set_content("<main>"+content+"</main>"+body)
                        assert page.evaluate(ZH_SEARCH,opts)==code
                page.set_content("<main>请完成安全验证</main>")
                assert page.evaluate(local.READ,site)=="SECURITY_BLOCK"
                page.set_content("<main>请先登录</main>")
                assert page.evaluate(local.READ,site)=="AUTH_REQUIRED"
                page.goto(card["url"])
                page.set_content(COMMENTS[site])
                spec = local.spec(site, card["url"], 1)
                assert page.evaluate(local.READ_COMMENTS,spec)==["怎么用"]
                assert page.evaluate(local.READ_COMMENTS,dict(spec,path="/wrong"))=="UNAVAILABLE"
                if site=="douyin":
                    html = ('<section data-e2e="comment-list"><div data-e2e="comment-item">'
                            '<div><div class="comment-item-info-wrap">昵称</div>'
                            '<div><span>求操作步骤</span></div><div>昨天</div>'
                            '<div class="comment-item-stats-container">回复</div></div>'
                            '<div data-e2e="comment-item"><div data-e2e="comment-level-1">嵌套</div></div>'
                            '</div></section>')
                    page.set_content(html)
                    assert page.evaluate(local.READ_COMMENTS,dict(spec,limit=8))==["求操作步骤"]
                    page.set_content(html.replace("comment-item-stats-container","other"))
                    assert page.evaluate(local.READ_COMMENTS,spec)==[]
                    for notice,code in [("暂无评论","EMPTY_RESULT"),("作者已关闭评论","COMMENTS_CLOSED"),
                                        ("登录后查看评论","AUTH_REQUIRED"),("请求频繁","RATE_LIMITED"),
                                        ("验证后继续，请完成验证","SECURITY_BLOCK")]:
                        page.set_content('<div data-e2e="comment-list">'+notice+'</div>')
                        assert page.evaluate(local.READ_COMMENTS,dict(spec,final=True))==code
                    page.set_content('<main></main>')
                    assert page.evaluate(local.READ_COMMENTS,dict(spec,final=True))=="UNAVAILABLE"
                    page.set_content(html+'<div role="dialog">请登录</div>')
                    assert page.evaluate(local.READ_COMMENTS,spec)=="AUTH_REQUIRED"
                page.set_content("<main>安全验证</main>" + COMMENTS[site])
                assert page.evaluate(local.READ_COMMENTS,spec)=="SECURITY_BLOCK"
                if site=="zhihu":
                    article="https://zhuanlan.zhihu.com/p/43"
                    page.goto(article)
                    opts=local.spec(site,article,5)
                    page.set_content('<div class="Comments-container"><div class="Editable"><div class="CommentContent">请输入评论</div></div>'
                                     '<div class="CommentContent">请问怎么选</div><div class="Comments-replies"><div class="CommentContent">回复</div></div></div>')
                    assert page.evaluate(local.READ_COMMENTS,opts)==["请问怎么选"]
                    page.set_content('<div class="Comments-container">还没有评论，发表第一个评论吧</div>')
                    assert page.evaluate(local.READ_COMMENTS,opts)=="EMPTY_RESULT"
                    page.set_content('<div class="Comments-container">评论已关闭</div>')
                    assert page.evaluate(local.READ_COMMENTS,opts)=="COMMENTS_CLOSED"
                page.close()
                print(site, "OK")
        finally:
            browser.close()
        with tempfile.TemporaryDirectory() as temp, patch.object(accounts,"state_dir",return_value=Path(temp)):
            data=accounts.fresh()
            accounts.add(data,"工作号")
            for alias,expected in [("默认",None),("工作号",None),("默认","默认"),("工作号","工作号")]:
                ctx=pw.chromium.launch_persistent_context(accounts.browser_dir(data,alias),
                    channel=channel,headless=True,chromium_sandbox=True)
                try:
                    ctx.route("**/*",lambda route:route.fulfill(content_type="text/html",body="test"))
                    page=ctx.new_page()
                    page.goto("https://example.invalid/")
                    assert page.evaluate("localStorage.getItem('test-alias')")==expected
                    page.evaluate("name=>localStorage.setItem('test-alias',name)",alias)
                finally:
                    ctx.close()
            print("Temporary profiles isolated across restarts")


if __name__=="__main__":
    run()
