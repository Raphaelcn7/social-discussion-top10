"""Read public search cards in an isolated browser. Users sign in on the sites."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import parse_qs, quote, unquote, urlsplit

from collect import CN, SITES, URLS, choose_posts, normalize, sample_threads
from visible import READ_COMMENTS, ZH_SEARCH, spec
from sampling import add_options, resolve, prefer_new
from accounts import browser_dir, load
from import_cards import convert
from setup_skill import interpreter, state_dir

HOME = {key: f"https://www.{key}.com/" for key in SITES}
SEARCH = {"xiaohongshu": "search_result?keyword={}&source=web_search_result_notes",
          "douyin": "search/{}?type=video", "zhihu": "search?type=content&q={}"}

# Limit the returned fields to public card metadata. No account or network inspection.
READ = r"""
site => {
  const texts = el => (el?.innerText || '').trim();
  const page = texts(document.body);
  if (/安全验证|请完成下列验证|拖动滑块|请完成验证|访问异常/.test(page.slice(0,900)))
    return 'SECURITY_BLOCK';
  if (/访问过于频繁|操作过于频繁|请求过于频繁/.test(page.slice(0,900))) return 'RATE_LIMITED';
  const result = [];
  const add = (a,title,metric) => {
    if (!a || !title || !a.href) return;
    const n = (metric || '').replace(/[,\s]/g,'').match(/\d+(?:\.\d+)?[千kKwW万亿]?\+?/);
    const link = new URL(a.href);
    result.push({url:link.origin+link.pathname, title:title.slice(0,220),
                 [site==='zhihu'?'votes':'likes']:n?n[0]:null});
  };
  if (site==='xiaohongshu') {
    for (const card of document.querySelectorAll('section.note-item, section:has(a[href*="/search_result/"]), section:has(a[href*="/explore/"])')) {
      const a=card.querySelector('a[href*="/search_result/"],a[href*="/explore/"]');
      const title=texts(card.querySelector('.title,.note-title,.footer a:not(.author) span'));
      add(a,title,texts(card.querySelector('.like-wrapper .count,.like-count,.count')));
    }
  } else if (site==='douyin') {
    for (const card of document.querySelectorAll('[data-e2e="scroll-list"] li, [data-e2e="search-result"] li')) {
      const a=card.querySelector('a[href*="/video/"],a[href*="/note/"]');
      if (!a) continue;
      const lines=texts(card).split(/\n+/).map(t=>t.trim()).filter(Boolean);
      const caption=texts(card.querySelector('[data-e2e="video-desc"],[data-e2e="search-card-desc"]'))
        || lines.filter(x=> !/^(@|\d+(?:\.\d+)?[万亿]?$|\d+:\d+|[\d-]+[年月日天小时前]+$)/.test(x))
                .sort((x,y)=>y.length-x.length)[0];
      const likes=texts(card.querySelector('[data-e2e="video-like-count"],[data-e2e="like-count"]'))
        || lines.find(x=>/^\d+(?:\.\d+)?[万亿]?$/.test(x));
      add(a,caption,likes);
    }
  } else {
    for(const card of document.querySelectorAll('.SearchResult-Card,.SearchResult-item,.List-item .ContentItem')) {
      const heading=card.querySelector('.ContentItem-title, h2');
      const a=heading?.querySelector('a[href*="/answer/"],a[href*="/question/"],a[href*="zhuanlan.zhihu.com/p/"]');
      add(a,texts(a)||texts(heading),texts(card.querySelector('.VoteButton--up,.Button.VoteButton--up')));
    }
  }
  if (document.querySelector('[class*="login-mask"],[class*="login-modal"],.signFlowModal')
      && /登录后查看|扫码登录|验证码登录|手机号登录/.test(page)) return 'AUTH_REQUIRED';
  if (result.length) return result;
  if (/登录后查看|登录后搜索|登录后才能|请先登录|扫码登录|验证码登录|手机号登录/.test(page)) return 'AUTH_REQUIRED';
  if (/没有找到相关结果|暂无搜索结果|暂无相关内容|找不到相关结果/.test(page)) return 'EMPTY';
  return null;
}
"""


def search_url(site, keyword):
    return HOME[site] + SEARCH[site].format(quote(keyword, safe=""))


def matches_search(current, site, keyword):
    expected = urlsplit(search_url(site, keyword))
    if current.scheme != "https" or current.hostname != expected.hostname:
        return False
    if unquote(current.path.rstrip("/")) != unquote(expected.path.rstrip("/")):
        return False
    query_key = {"xiaohongshu": "keyword", "zhihu": "q"}.get(site)
    return not query_key or parse_qs(current.query).get(query_key) == [keyword]


def read_page(page, site, keyword, limit, scroll_limit=4):
    url = search_url(site, keyword)
    response = page.goto(url, wait_until="domcontentloaded", timeout=35000)
    if response and response.status in (401, 403, 429):
        return {401: "AUTH_REQUIRED", 403: "SECURITY_BLOCK", 429: "RATE_LIMITED"}[response.status]
    seen = {}
    rows = None
    deadline = time.monotonic() + 18
    scrolls, stale = 0, 0
    while time.monotonic() < deadline:
        page.wait_for_timeout(1000)
        current = urlsplit(page.url)
        if current.hostname != urlsplit(url).hostname:
            return "UNAVAILABLE"
        if re.search(r"/(signin|login|passport)(/|$)", current.path):
            return "AUTH_REQUIRED"
        if re.search(r"/(captcha|verify|challenge)(/|$)", current.path):
            return "SECURITY_BLOCK"
        rows = (page.evaluate(ZH_SEARCH,{"keyword":keyword,"limit":limit})
                if site=="zhihu" else page.evaluate(READ, site))
        if isinstance(rows, str):
            if rows in ("EMPTY","EMPTY_RESULT"):
                rows="EMPTY"
                break
            if rows=="PAGE_NOT_READY":
                continue
            return rows
        if not rows:
            continue
        # A redirect to the home feed must never count as a keyword search.
        if not matches_search(current, site, keyword):
            return "UNAVAILABLE"
        before = len(seen)
        for row in rows:
            if re.fullmatch(URLS[site], row["url"]):
                seen.setdefault(row["url"], row)
        stale = stale+1 if len(seen) == before else 0
        if len(seen) >= limit or stale >= 2 or scrolls >= scroll_limit:
            break
        page.mouse.wheel(0, 1200)
        scrolls += 1
    if seen:
        return list(seen.values())[:limit]
    return [] if rows == "EMPTY" else "UNAVAILABLE"


def read_details(page, site, cards, args, error_type):
    if not isinstance(cards, list):
        return {}
    posts = normalize(site, cards)
    def read(post):
        url = post["url"]
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=25000)
            if response and response.status >= 400:
                comments = {401: "AUTH_REQUIRED", 403: "SECURITY_BLOCK",
                            429: "RATE_LIMITED"}.get(response.status, "UNAVAILABLE")
            else:
                page.wait_for_timeout(3000)
                comments = page.evaluate(READ_COMMENTS, spec(site, url, args.comments))
                if site in ("douyin","zhihu") and comments == []:
                    page.wait_for_timeout(3000)
                    comments = page.evaluate(READ_COMMENTS, dict(spec(site, url, args.comments),final=True))
        except error_type:
            comments = "UNAVAILABLE"
        if not isinstance(comments, list):
            raise RuntimeError(comments if isinstance(comments,str) else "UNAVAILABLE")
        next(c for c in cards if c["url"] == post["_raw"])["comments"] = comments[:args.comments]
        return comments
    if site in ("zhihu","douyin"):
        info = sample_threads(site,posts,args,read)
        info["selection"] = {p["id"]:p["selection_reason"] for p in posts if p.get("comment_status")}
        return info
    eligible = prefer_new(posts, args.recent)
    info = {"recent_skipped":len(posts)-len(eligible)}
    if args.comments:
        for post in choose_posts(eligible, args.keyword, args.sample):
            try:
                if not read(post):
                    raise RuntimeError("NOT_VISIBLE")
            except RuntimeError as exc:
                info["detail_errors"] = [f"{post['id']} comments {exc}"]
                break
    return info


def search(ctx, args, error_type):
    report = {"keyword": args.keyword, "time": datetime.now(CN).isoformat(timespec="seconds"), "sites": {}}
    details = {}
    for site in dict.fromkeys(args.sites):
        page = ctx.new_page()
        try:
            scrolls = int(args.sampling=="expanded") if site=="zhihu" else 4
            cards = read_page(page,site,args.keyword,args.limit,scrolls)
            details[site] = read_details(page, site, cards, args, error_type)
        except error_type:
            cards = "UNAVAILABLE"
        finally:
            if not page.is_closed():
                page.close()
        report["sites"][site] = cards
        print(SITES[site], len(cards) if isinstance(cards, list) else cards, flush=True)
    results = convert(report)
    for site, info in details.items():
        selection = info.pop("selection",{})
        results["sites"][site].update(info)
        for item in results["items"]:
            if item["id"] in selection:
                item["selection_reason"] = selection[item["id"]]
                item["comment_status"] = info["comment_checks"][item["id"]]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    return 0 if results["items"] else 2


def check(pw, error_type):
    for channel in ("chrome", "msedge", "chromium"):
        try:
            browser = pw.chromium.launch(channel=channel, headless=True, chromium_sandbox=True, timeout=16000)
        except error_type:
            continue
        browser.close()
        (state_dir() / "channel").write_text(channel, encoding="ascii")
        print("Browser OK", channel)
        return 0
    if Path(pw.chromium.executable_path).is_file():
        sys.exit("浏览器无法启动，请检查系统组件和运行权限。不要禁用浏览器沙箱。")
    return 3


def main():
    parser = argparse.ArgumentParser(description="三平台热议榜专用浏览器")
    parser.add_argument("action", choices=("check", "login", "search"))
    parser.add_argument("keyword", nargs="?")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--account")
    parser.add_argument("--sites", nargs="+", choices=SITES, default=list(SITES))
    parser.add_argument("--limit", type=int, choices=range(1,31), default=30)
    add_options(parser)
    parser.add_argument("--recent-file", type=Path, help=argparse.SUPPRESS)
    args = resolve(parser.parse_args())
    args.recent = set(json.loads(args.recent_file.read_text("utf-8"))) if args.recent_file else set()
    if args.action == "search":
        if not (args.keyword or "").strip() or len(args.keyword)>200 or not args.out or args.out.exists():
            parser.error("需要 1 至 200 字的关键词和新的 --out 路径")
    runtime = interpreter()
    if not runtime.is_file():
        parser.error("未找到此 Python 版本对应的环境，请用同一版本执行 setup_skill.py --in-place --mode browser")
    if Path(sys.prefix).resolve() != runtime.parent.parent.resolve():
        return subprocess.call([runtime, "-B", "-X", "utf8", Path(__file__).resolve(), *sys.argv[1:]])
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(state_dir() / "browsers")
    from playwright.sync_api import sync_playwright, Error
    with sync_playwright() as pw:
        if args.action == "check":
            return check(pw, Error)
        channel = (state_dir() / "channel").read_text(encoding="ascii").strip()
        if channel not in ("chrome", "msedge", "chromium"):
            parser.error("浏览器配置无效，请重新自检")
        try:
            data = load()
            aliases = {data["active"][s] for s in args.sites}
            if not args.account and len(aliases)!=1:
                parser.error("已选多套账号，请使用 search.py 分站查询")
            profile = browser_dir(data, args.account or next(iter(aliases)))
        except (ValueError,KeyError,TypeError,OSError) as exc:
            parser.error(f"无法确认指定账号 {exc}")
        if profile.is_symlink():
            parser.error("拒绝使用链接目录作为专用浏览器配置")
        profile.mkdir(exist_ok=True, mode=0o700)
        try:
            ctx = pw.chromium.launch_persistent_context(profile, channel=channel,
                        chromium_sandbox=True, headless=False, accept_downloads=False)
        except Error:
            parser.error("无法启动专用浏览器。请确认上次登录窗口已关闭且有图形桌面权限。")
        try:
            if args.action == "search":
                return search(ctx, args, Error)
            print("请在专用窗口自行登录各站，完成后关闭这个窗口。", flush=True)
            first = ctx.pages[0] if ctx.pages else ctx.new_page()
            for idx, site in enumerate(dict.fromkeys(args.sites)):
                page = ctx.new_page() if idx else first
                try:
                    page.goto(HOME[site], wait_until="commit", timeout=20000)
                except Error:
                    print(SITES[site], "页面未加载，请在浏览器中确认。", flush=True)
            try:
                while ctx.pages:
                    current = ctx.pages[0]
                    try:
                        current.wait_for_timeout(500)
                    except Error:
                        if not current.is_closed():
                            break
            except (Error, IndexError):
                pass
            print("登录窗口已关闭，尚未验证搜索权限。")
            return 0
        finally:
            try:
                ctx.close()
            except Error:
                pass


if __name__ == "__main__":
    sys.exit(main())
