"""Read text already displayed on one public detail page. No extra API calls."""
from contextlib import contextmanager
import json
import secrets
import subprocess
import time
from urllib.parse import quote, urlsplit


READ_COMMENTS = r"""
({site, path, limit, final=false}) => {
  const visible = el=>!!el?.getClientRects().length;
  const overlay = [...document.querySelectorAll('[role="dialog"],.signFlowModal,.SignFlow,[class*="login-mask"],[class*="login-modal"]')]
      .filter(visible).map(n=>n.innerText).join('\n');
  const body = overlay + '\n' + (document.body?.innerText || '').slice(0,1500);
  if (/安全验证|请完成验证|拖动滑块|访问异常|验证码验证/.test(body) ||
      /\/(verify|captcha|challenge)\b/.test(location.pathname)) return 'SECURITY_BLOCK';
  if (/过于频繁|请求频繁|访问频繁/.test(body)) return 'RATE_LIMITED';
  if (/拒绝访问|禁止访问|访问受限|暂时无法访问|访问被限制|Access Denied/i.test(body)) return 'ACCESS_DENIED';
  if (/登录后查看评论|请先登录|扫码登录|验证码登录|登录后才能|登录后可查看|登录后浏览|登录后可见/.test(body) ||
      /登录|验证身份/.test(overlay) ||
      /\/(passport|login|signin)\b/.test(location.pathname)) return 'AUTH_REQUIRED';
  const article=site==='zhihu' && /^\/p\/\d+$/.test(path);
  const hosts=article?['zhuanlan.zhihu.com']:[site+'.com','www.'+site+'.com'];
  if (location.protocol !== 'https:' || !hosts.includes(location.hostname))
    return 'UNAVAILABLE';
  const actual = location.pathname.replace(/\/$/,'');
  if (actual !== path && !(site==='xiaohongshu' && /^\/(explore|note|search_result)\//.test(actual)
      && actual.split('/').pop() === path.split('/').pop())) return 'UNAVAILABLE';
  const selector = {
    xiaohongshu: '.comments-container .parent-comment > .comment-item .content .note-text, .comments-container .parent-comment > .comment-item > .comment-inner-container .content',
    douyin: '[data-e2e="comment-item"] [data-e2e="comment-level-1"], [data-e2e="comment-item"] [data-e2e="comment-content"], [data-e2e="comment-list"] [data-e2e="comment-level-1"]',
    zhihu: '.Comments-container .CommentItem-content, .Comments-container .CommentContent'
  }[site];
  const comments = [];
  if (site==='douyin') {
    const areas=[...document.querySelectorAll('[data-e2e="comment-list"],[data-e2e="comment-container"],[data-e2e="comment-header"]')].filter(visible);
    const notices=[];
    for(const area of areas) {
      const walker=document.createTreeWalker(area,NodeFilter.SHOW_TEXT);
      for(let n=walker.nextNode();n;n=walker.nextNode()) {
        if(!visible(n.parentElement) || n.parentElement.closest('[data-e2e="comment-item"],[data-e2e="comment-level-1"],[data-e2e="comment-content"],[contenteditable]')) continue;
        notices.push(n.textContent.trim());
      }
    }
    if(notices.some(t=>/登录后|请先登录/.test(t))) return 'AUTH_REQUIRED';
    if(notices.some(t=>/请完成验证|安全验证|拖动滑块/.test(t))) return 'SECURITY_BLOCK';
    if(notices.some(t=>/访问受限|拒绝访问|暂时无法访问/.test(t))) return 'ACCESS_DENIED';
    if(notices.some(t=>/访问频繁|请求频繁|操作频繁|过于频繁|稍后重试/.test(t))) return 'RATE_LIMITED';
    if(![...document.querySelectorAll('[data-e2e="comment-item"]')].some(visible)) {
      if(notices.some(t=>/^(作者已关闭评论|评论已关闭|暂不支持评论|评论区已关闭)/.test(t))) return 'COMMENTS_CLOSED';
      if(final && notices.some(t=>/^(暂无评论|还没有评论|暂时没有评论|还没有人评论|暂无相关评论)/.test(t))) return 'EMPTY_RESULT';
      if(final && !areas.length && !visible(document.querySelector('[data-e2e="video-desc"],[data-e2e="video-detail"],[data-e2e="video-player"]'))) return 'UNAVAILABLE';
    }
  }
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
    if (site==='zhihu') {
      if (item.closest('form, .Editable, [contenteditable], .CommentItem-reply, .NestComment--child, [data-level="2"], .Comments-replies')) continue;
      if (item.parentElement?.closest('.CommentContent,.CommentItem-content')) continue;
      const parent = item.closest('.AnswerItem');
      if (!article && (!parent || parent.closest('.RelatedAnswers'))) continue;
      if (!article && ![...parent.querySelectorAll('a[href]')].some(n=>{
        try {return new URL(n.href,location.href).pathname===path} catch {return false}
      })) continue;
    }
    const root = item.closest('[data-e2e="comment-item"],.comment-item,.CommentItem') || item;
    if (used.has(root) || root.parentElement?.closest('[data-e2e="comment-item"]')) continue;
    const text = (item.innerText || '').trim();
    if (!text) continue;
    used.add(root);
    comments.push(text.slice(0,400));
    if (comments.length >= limit) break;
  }
  if (site==='zhihu' && !comments.length) {
    const area = document.querySelector('.Comments-container');
    const hint = area?.innerText || '';
    if (/登录后(查看|阅读)评论|请先登录/.test(hint)) return 'AUTH_REQUIRED';
    if (/过于频繁|稍后重试/.test(hint)) return 'RATE_LIMITED';
    if (/安全验证|请完成验证/.test(hint)) return 'SECURITY_BLOCK';
    if (/访问受限|拒绝访问/.test(hint)) return 'ACCESS_DENIED';
    if (/暂时无法查看|评论已关闭|禁止评论|评论区已关闭/.test(hint)) return 'COMMENTS_CLOSED';
    if (/还没有评论|暂无评论|暂时没有评论|目前没有评论/.test(hint)) return 'EMPTY_RESULT';
    if (final && !visible(area) && !visible(document.querySelector('.AnswerItem,.Post-Main,.Post-RichText'))) return 'UNAVAILABLE';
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
                          "EMPTY_RESULT", "COMMENTS_CLOSED", "UNAVAILABLE", "NO_VALID_CARDS", "PAGE_NOT_READY"):
        raise RuntimeError(raw.strip('"'))
    try:
        return json.loads(raw)
    except ValueError:
        raise RuntimeError("BAD_RESPONSE") from None


def opencli_comments(command, url, limit):
    with owned_page(command, url) as run:
        site = "zhihu" if urlsplit(url).hostname == "zhuanlan.zhihu.com" else "douyin"
        payload = spec(site, url, limit)
        rows = evaluate(run, READ_COMMENTS, payload)
        if rows == []:
            time.sleep(3)  # One local layout check; never reload the page.
            rows = evaluate(run, READ_COMMENTS, dict(payload,final=True))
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
    const votes=card.querySelector('.VoteButton--up')?.innerText?.replace(/\s+/g,'').match(/\d[\d,.]*[万亿]?/)?.[0] || null;
    const inner=card.querySelector('.RichContent-inner .RichText,.RichContent-inner');
    const excerpt=visible(inner)?inner.innerText.replace(/^[^\n：:]{1,32}：/,'').replace(/阅读全文\s*\u200b?$/,'').trim().slice(0,400):'';
    const controls=[...card.querySelectorAll('button,[role="button"],.ContentItem-action')].filter(visible);
    const labels=controls.flatMap(b=>[b.innerText,b.getAttribute('aria-label'),b.getAttribute('title')])
      .filter(Boolean).map(t=>t.normalize('NFKC').replace(/[\u200b-\u200f\ue000-\uf8ff]/g,'').trim());
    const counts=labels.map(t=>t.match(/(?:^|[^\d,.])(\d[\d,]*(?:\.\d+)?[万亿]?)\s*条?\s*评论(?:$|\s)/)?.[1]
      || t.match(/^评论\s*[(（]?\s*(\d[\d,]*(?:\.\d+)?[万亿]?)[)）]?$/)?.[1]);
    const num=counts.find(Boolean) || (labels.some(t=>/^(暂无评论|还没有评论)$/.test(t))?'0':null);
    rows.push({url, title:title.slice(0,220), votes, excerpt, comment_count:num});
    seen.add(url);
    if (rows.length>=limit) break;
  }
  if(rows.length) return rows;
  if(/没有找到相关结果|没有找到匹配|未找到相关|暂无相关内容|没有找到任何/.test(body)) return 'EMPTY_RESULT';
  return 'PAGE_NOT_READY';
}
"""


def zhihu_search(command, keyword, limit, expanded=False):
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
        if expanded and rows and len(rows)<limit:
            # Use the same results page. Check for access prompts again before reading.
            run("scroll", "down", "--amount", "1800")
            time.sleep(2)
            more = evaluate(run, ZH_SEARCH, params)
            if not isinstance(more, list) or not all(isinstance(r, dict) for r in more):
                raise RuntimeError("BAD_RESPONSE")
            rows = list({r["url"]:r for r in rows+more}.values())
        return rows[:limit]
