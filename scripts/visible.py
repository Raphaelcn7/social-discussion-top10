"""Read text already displayed on one public detail page. No extra API calls."""
from contextlib import contextmanager
import json
import secrets
import subprocess
import time
from urllib.parse import quote, urlsplit


READ_COMMENTS = r"""
({site, path, limit}) => {
  const body = (document.body?.innerText || '').slice(0,1500);
  if (/安全验证|请完成验证|拖动滑块|访问异常|验证码验证/.test(body) ||
      /\/(verify|captcha|challenge)\b/.test(location.pathname)) return 'SECURITY_BLOCK';
  if (/过于频繁|请求频繁|访问频繁/.test(body)) return 'RATE_LIMITED';
  if (/拒绝访问|禁止访问|访问受限|暂时无法访问|访问被限制|Access Denied/i.test(body)) return 'ACCESS_DENIED';
  if (/登录后查看评论|请先登录|扫码登录|验证码登录|登录后才能|登录后可查看/.test(body) ||
      /\/(passport|login|signin)\b/.test(location.pathname)) return 'AUTH_REQUIRED';
  if (location.protocol !== 'https:' || ![site+'.com','www.'+site+'.com'].includes(location.hostname))
    return 'UNAVAILABLE';
  const actual = location.pathname.replace(/\/$/,'');
  if (actual !== path && !(site==='xiaohongshu' && /^\/(explore|note|search_result)\//.test(actual)
      && actual.split('/').pop() === path.split('/').pop())) return 'UNAVAILABLE';
  const selector = {
    xiaohongshu: '.comments-container .parent-comment > .comment-item .content .note-text, .comments-container .parent-comment > .comment-item > .comment-inner-container .content',
    douyin: '[data-e2e="comment-item"] [data-e2e="comment-level-1"], [data-e2e="comment-item"] [data-e2e="comment-content"], [data-e2e="comment-list"] [data-e2e="comment-level-1"]',
    zhihu: '.Comments-container .CommentItem-content, .Comments-container [class*="CommentContent"]'
  }[site];
  const comments = [];
  const used = new Set();
  const nodes = [...document.querySelectorAll(selector)];
  if (site === 'douyin') {
    for (const header of document.querySelectorAll('[data-e2e="comment-list"] [data-e2e="comment-item"] .comment-item-info-wrap')) {
      const content = header.nextElementSibling;
      if (!content?.querySelector('span') || !header.parentElement.querySelector('[class*="comment-item-stats"]')) continue;
      if (content.querySelector('button, [role="button"], [data-e2e="video-comment-more"], a[href*="/user/"]')) continue;
      nodes.push(content);
    }
  }
  for (const item of nodes) {
    if (!item.getClientRects().length || item.closest('[hidden], [aria-hidden="true"], .reply-container, [data-e2e="comment-level-2"]')) continue;
    const root = item.closest('[data-e2e="comment-item"],.comment-item,.CommentItem') || item;
    if (used.has(root) || root.parentElement?.closest('[data-e2e="comment-item"]')) continue;
    const text = (item.innerText || '').trim();
    if (!text) continue;
    used.add(root);
    comments.push(text.slice(0,400));
    if (comments.length >= limit) break;
  }
  return comments;
}
"""


def spec(site, url, limit):
    return dict(site=site, path=urlsplit(url).path, limit=limit)


@contextmanager
def owned_page(command, url):
    """Only the selected profile and a disposable tab. No auth or storage inspection."""
    prefix = [*command, "browser", "discussion-" + secrets.token_hex(6)]

    def run(*tail):
        try:
            result = subprocess.run([*prefix, *tail], capture_output=True, timeout=40,
                                    encoding="utf-8", errors="replace")
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError("UNAVAILABLE") from None
        if result.returncode:
            message = (result.stderr or '') + (result.stdout or '')
            for marker, status in (('429','RATE_LIMITED'), ('403','ACCESS_DENIED'), ('401','AUTH_REQUIRED'),
                                   ('CAPTCHA','SECURITY_BLOCK'), ('SECURITY_BLOCK','SECURITY_BLOCK'),
                                   ('AUTH_REQUIRED','AUTH_REQUIRED'), ('RATE_LIMIT','RATE_LIMITED')):
                if marker in message:
                    raise RuntimeError(status)
            raise RuntimeError("UNAVAILABLE")
        return result.stdout

    try:
        run("open", url)
        time.sleep(3)
        yield run
    finally:
        try:
            run("close")
        except RuntimeError:
            pass


def evaluate(run, script, payload):
    raw = run("eval", f"({script})({json.dumps(payload)})").strip()
    if raw.strip('"') in ("AUTH_REQUIRED", "SECURITY_BLOCK", "RATE_LIMITED", "ACCESS_DENIED",
                          "EMPTY_RESULT", "UNAVAILABLE", "NO_VALID_CARDS", "PAGE_NOT_READY"):
        raise RuntimeError(raw.strip('"'))
    try:
        return json.loads(raw)
    except ValueError:
        raise RuntimeError("BAD_RESPONSE") from None


def opencli_comments(command, url, limit):
    with owned_page(command, url) as run:
        payload = spec("douyin", url, limit)
        rows = evaluate(run, READ_COMMENTS, payload)
        if rows == []:
            time.sleep(3)  # One local layout check; never reload the page.
            rows = evaluate(run, READ_COMMENTS, payload)
        if not isinstance(rows, list) or not all(isinstance(r, str) for r in rows):
            raise RuntimeError("UNAVAILABLE")
        return rows[:limit]


ZH_SEARCH = r"""
({keyword,limit}) => {
  const body=(document.body?.innerText || '').slice(0,1800);
  const visible=el=>!!el?.getClientRects().length;
  if (location.hostname!=='www.zhihu.com' || location.protocol!=='https:') return 'UNAVAILABLE';
  if (/访问频繁|过于频繁|请求频繁/.test(body)) return 'RATE_LIMITED';
  if (/安全验证|请完成验证|访问异常|验证后继续|拖动滑块|异常流量/.test(body) ||
      /\/(captcha|verify|challenge)\b/.test(location.pathname)) return 'SECURITY_BLOCK';
  if (/拒绝访问|禁止访问|访问受限|暂时无法访问|访问被限制|Access Denied/i.test(body)) return 'ACCESS_DENIED';
  if (/^\/(signin|login|passport)\b/.test(location.pathname) ||
      [...document.querySelectorAll('.signFlowModal,.SignFlow,.SignContainer-root')].some(visible) ||
      /请先登录|登录后搜索|登录后查看|登录后即可|扫码登录|验证码登录/.test(body)) return 'AUTH_REQUIRED';
  if (location.pathname!=='/search' || new URLSearchParams(location.search).get('q')!==keyword)
    return 'UNAVAILABLE';
  const rows=[], seen=new Set();
  for (const a of document.querySelectorAll('.ContentItem-title a[href],.SearchResult-Card h2 a[href],.SearchResult-item h2 a[href]')) {
    if(!visible(a)) continue;
    const card=a.closest('.ContentItem,.SearchResult-Card,.SearchResult-item,.List-item');
    if(!card) continue;
    const link=new URL(a.href);
    const url=link.origin+link.pathname;
    if(seen.has(url) || !/^https:\/\/(www\.zhihu\.com\/question\/\d+(\/answer\/\d+)?|zhuanlan\.zhihu\.com\/p\/\d+)\/?$/.test(url)) continue;
    const title=a.innerText.trim();
    if(!title) continue;
    const votes=card.querySelector('.VoteButton--up')?.innerText?.match(/[\d,.]+[万亿]?/)?.[0] || null;
    const inner=card.querySelector('.RichContent-inner .RichText,.RichContent-inner');
    const excerpt=visible(inner)?inner.innerText.replace(/^[^\n：:]{1,32}：/,'').replace(/阅读全文\s*\u200b?$/,'').trim().slice(0,400):'';
    const commentButton=[...card.querySelectorAll('button')].find(b=>visible(b)&&/^\s*[\d,.]+[万亿]?\s*条评论\s*$/.test(b.innerText));
    const num=commentButton?.innerText?.match(/[\d,.]+[万亿]?/)?.[0] || null;
    rows.push({url, title:title.slice(0,220), votes, excerpt, comment_count:num});
    seen.add(url);
    if (rows.length>=limit) break;
  }
  if(rows.length) return rows;
  if(/没有找到相关结果|没有找到匹配|未找到相关|暂无相关内容|没有找到任何/.test(body)) return 'EMPTY_RESULT';
  return 'PAGE_NOT_READY';
}
"""


def zhihu_search(command, keyword, limit):
    url = "https://www.zhihu.com/search?type=content&q=" + quote(keyword, safe="")
    with owned_page(command, url) as run:
        params = dict(keyword=keyword, limit=limit)
        try:
            rows = evaluate(run, ZH_SEARCH, params)
        except RuntimeError as exc:
            if str(exc) != "PAGE_NOT_READY":
                raise
            time.sleep(3)
            rows = evaluate(run, ZH_SEARCH, params)
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise RuntimeError("BAD_RESPONSE")
        return rows[:limit]
