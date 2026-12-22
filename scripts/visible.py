"""Read text already displayed on one public detail page. No extra API calls."""
import json
import secrets
import subprocess
import time
from urllib.parse import urlsplit


READ_COMMENTS = r"""
({site, path, limit}) => {
  const body = (document.body?.innerText || '').slice(0,1500);
  if (/安全验证|请完成验证|拖动滑块|访问异常|验证码验证/.test(body) ||
      /\/(verify|captcha|challenge)\b/.test(location.pathname)) return 'SECURITY_BLOCK';
  if (/过于频繁|请求频繁|访问频繁/.test(body)) return 'RATE_LIMITED';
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
  for (const item of document.querySelectorAll(selector)) {
    if (!item.getClientRects().length || item.closest('[hidden], [aria-hidden="true"], .reply-container, [data-e2e="comment-level-2"]')) continue;
    const root = item.closest('[data-e2e="comment-item"],.comment-item,.CommentItem') || item;
    if (used.has(root)) continue;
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


def opencli_comments(command, url, limit):
    """Use an owned tab on the already selected connection, never a user's existing tab."""
    prefix = [*command, "browser", "discussion-" + secrets.token_hex(6)]

    def run(*tail):
        try:
            result = subprocess.run([*prefix, *tail], capture_output=True, timeout=40,
                                    encoding="utf-8", errors="replace")
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError("UNAVAILABLE") from None
        if result.returncode:
            raise RuntimeError("UNAVAILABLE")
        return result.stdout

    try:
        run("open", url)
        time.sleep(3)
        payload = json.dumps(spec("douyin", url, limit))
        data = run("eval", f"({READ_COMMENTS})({payload})").strip()
        if data.strip('"') in ("AUTH_REQUIRED", "SECURITY_BLOCK", "RATE_LIMITED"):
            raise RuntimeError(data.strip('"'))
        try:
            rows = json.loads(data)
        except ValueError:
            raise RuntimeError("UNAVAILABLE") from None
        if not isinstance(rows, list) or not all(isinstance(r, str) for r in rows):
            raise RuntimeError("UNAVAILABLE")
        return rows[:limit]
    finally:
        try:
            run("close")
        except RuntimeError:
            pass
