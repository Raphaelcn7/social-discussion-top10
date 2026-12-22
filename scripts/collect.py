"""Collect public search cards with the installed read-only OpenCLI adapters."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from visible import opencli_comments, zhihu_search
from sampling import add_options, resolve, prefer_new

SITES = {"xiaohongshu": "小红书", "douyin": "抖音", "zhihu": "知乎"}
PREFIX = dict(zip(SITES, "XDZ"))
CN = timezone(timedelta(hours=8))
URLS = {
    "xiaohongshu": r"https://(?:www\.)?xiaohongshu\.com/(?:explore|search_result|note)/([a-fA-F0-9]{24})",
    "douyin": r"https://(?:www\.)?douyin\.com/(?:video|note)/(\d+)",
    "zhihu": r"https://(?:www\.zhihu\.com/question/(\d+)(?:/answer/\d+)?|zhuanlan\.zhihu\.com/p/(\d+))",
}


def clean(value, limit=220):
    return " ".join(str(value or "").split())[:limit]


def count(value):
    s = unicodedata.normalize("NFKC", str(value)).replace(",", "").strip().lower()
    match = re.fullmatch(r"(\d{1,14}(?:\.\d+)?)\s*([千k万w亿m]?)\+?", s)
    if not match:
        return None
    unit = {"": 1, "千": 1000, "k": 1000, "万": 10000, "w": 10000, "亿": 10**8, "m": 10**6}
    return int(Decimal(match[1]) * unit[match[2]])


def opencli_command():
    exe = shutil.which("opencli")
    if not exe:
        raise RuntimeError("OPENCLI_MISSING")
    if os.name != "nt" or Path(exe).suffix.lower() not in (".cmd", ".bat"):
        return [exe]
    # Bypass cmd.exe argument expansion for keywords and signed result links.
    wrapper = Path(exe).read_text(encoding="utf-8", errors="replace")
    node = shutil.which("node")
    for rel in re.findall(r'"%(?:~dp0|dp0%)[\\/]*([^"\r\n]+?opencli[\\/]dist[\\/]src[\\/]main\.js)"', wrapper, re.I):
        main = (Path(exe).parent / rel).resolve()
        if node and main.is_file():
            return [node, str(main)]
    raise RuntimeError("OPENCLI_LAUNCHER")


def run_cli(command, site, action, target, *options):
    args = command + [site, action, "--window", "background", "-f", "json", *options, "--", target]
    try:
        proc = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace", timeout=65)
    except subprocess.TimeoutExpired:
        raise RuntimeError("TIMEOUT") from None
    except OSError:
        raise RuntimeError("LAUNCH_FAILED") from None
    if proc.returncode:
        err = proc.stderr + "\n" + proc.stdout
        for pattern, code in [
            ("multiple .*profiles|profile.*not connected|unknown profile", "PROFILE_NEEDED"),
            ("extension.*not connected|bridge.*not connected|daemon.*not reachable|not supported in Owl", "BRIDGE_OFFLINE"),
            ("SECURITY_BLOCK|CAPTCHA|验证码|安全验证|风控|访问异常|risk control", "SECURITY_BLOCK"),
            ("HTTP 403|ACCESS_DENIED|拒绝访问|访问受限", "ACCESS_DENIED"),
            ("RATE_LIMIT|HTTP 429|too many requests|限流|过于频繁", "RATE_LIMITED"),
            ("AUTH_REQUIRED|login wall|登录后|HTTP 401|请登录", "AUTH_REQUIRED"),
            ("EMPTY_RESULT|NO_RESULTS", "EMPTY_RESULT"),
            ("timed out|timeout", "TIMEOUT"),
        ]:
            if re.search(pattern, err, re.I):
                raise RuntimeError(code)
        raise RuntimeError({66: "EMPTY_RESULT", 69: "BRIDGE_OFFLINE", 75: "TIMEOUT",
                            77: "AUTH_REQUIRED"}.get(proc.returncode, "CLI_ERROR_" + str(proc.returncode)))
    try:
        payload = json.loads(proc.stdout)
        if isinstance(payload, dict):
            payload = payload.get("data", payload.get("rows"))
        if not isinstance(payload, list) or not all(isinstance(row, dict) for row in payload):
            raise ValueError
        return payload
    except ValueError:
        raise RuntimeError("BAD_RESPONSE") from None


def sample_text(value):
    value = re.sub(r"https?://\S+|@[\w.-]+|(?<!\d)1[3-9]\d{9}(?!\d)", "[已略]", clean(value, 1200))
    return value[:400]


def comments_for(rows, aliases, limit):
    """Keep public text and a random within-run key, never nicknames or profile URLs."""
    output = []
    for row in rows:
        if len(output) >= limit:
            break
        if isinstance(row, str):
            row = {"text": row}
        if not isinstance(row, dict):
            raise ValueError("评论需为文本或对象")
        body = sample_text(row.get("text") or row.get("content"))
        if not body:
            continue
        entry = {"text": body}
        uid = row.get("userId") or row.get("author_id")
        if isinstance(uid, (int, str)) and str(uid).strip().lower() not in ("", "0", "-1", "null", "unknown", "anonymous", "匿名", "匿名用户"):
            entry["actor"] = aliases.setdefault(str(uid), secrets.token_hex(12))
        if row.get("is_reply") in (True, "true", "1") or row.get("reply_to") or count(row.get("reply_rank")):
            entry["reply"] = True
        output.append(entry)
    return output


INTENTS = (
    ("求助或障碍", r"求助|求教|请教|请问|求推荐|怎么办|怎么解决|失败|报错|没抢到|来不及|去不了|不能用|踩坑|避坑|避开|避雷|有必要"),
    ("选择与条件", r"怎么选|选哪|能不能|能否|可不可以|适合|区别|对比|值不值|推荐吗|要不要|多少钱|收费|价格|预算|几点|什么时候|需要|限[制额]|预约|有哪些"),
    ("具体做法", r"怎么|如何|怎样|哪里|哪儿|在哪|步骤|从哪|入口|时间表|路线|定位|参数|攻略|机位|教程|清单|保姆级|技巧|手把手|指南|实测|设置|配置|教你|建议|地址|地点"),
    ("服务咨询", r"档期|报名|咨询|预订|定制|报价|售后|上门|租赁|租借"),
)


def grams(text):
    s = re.sub(r"[\W_]", "", unicodedata.normalize("NFKC",text).casefold())
    return {s[i:i+2] for i in range(len(s)-1)} or {s}


def choose_posts(rows, keyword, sample):
    """Select whole posts before reading any replies. Never filter individual comments by intent."""
    query = grams(keyword)
    creative_query = re.search(r"(?i)(?<![a-z])AI(?![a-z])|生成|模型|人工智能|合成|生图",keyword)
    pool = []
    for row in rows:
        title = row["title"]
        main = title.split("#",1)[0].strip() or title
        text = title + " " + row.get("excerpt","")
        tokens = grams(title)
        overlap = len(query & tokens) / len(query)
        context = len(query & grams(text)) / len(query)
        if len(keyword) == 1:
            overlap = context = float(keyword.casefold() in text.casefold())
        if not context and len(keyword)>1:
            continue
        if len(query)>1 and not overlap and context<.5:
            continue
        if not creative_query:
            generated = re.search(r"(?i)AI(?:生成|创作|写真|绘画|生图|制图)|#AI[^\s#]{0,12}(?:人像|写真|插画)|人工智能生成|文生图|图生图|生成式(?:图像|影像)",title)
            model_review = re.search(r"模型.{0,6}(?:测评|评测|实测)",title) and re.search(r"(?i)AI|合成|生成|提示词|生图",text)
            if generated or model_review:
                continue
        if row.get("comment_count") == 0:
            continue
        cues = [(name,weight) for (name,pattern),weight in zip(INTENTS,(0.52,0.36,0.28,0.24))
                if re.search(pattern,text)]
        score = .53*overlap + .17*context + .12*len(query & grams(main))/len(query)
        if cues:
            name = cues[0][0]
            score += max(w for _,w in cues) + min(.16,.08*(len(cues)-1))
        else:
            name = "主题相关"
        if re.search(r"求|请问|如何|怎么|[?？]",main):
            score += .12
        if re.search(r"纯分享|随手拍|好漂亮|好美|返图|记录一下|氛围感拉满|太美了",main) and not cues:
            score -= .20
        if re.search(r"私信我|加微信|限时福利|扫码领取|关注有礼|评论区扣",text):
            score -= .50
        available = bool(row.get("comment_count"))
        if available:
            score += .14
        # A shown count is stronger evidence than an unknown one, never a demand score.
        pool.append((row,tokens,name,score,available))
    picked, covered, prior = [], set(), []
    while pool and len(picked)<sample:
        def value(entry):
            _, tokens, name, score, available = entry
            similarity = max((len(tokens & s)/len(tokens | s) for s in prior), default=0)
            # Repeating a broad intent costs one cue bonus. Penalize near-copy titles more.
            return (available, score - .5*similarity - .08*(name in covered))
        best = max(pool,key=value)
        pool.remove(best)
        row,tokens,name,score,available = best
        if any(len(tokens & s)/len(tokens | s)>.87 for s in prior):
            continue
        row["selection_reason"]=name
        picked.append(row)
        covered.add(name)
        prior.append(tokens)
    return picked


def normalize(site, rows):
    """One card per post or Zhihu question. Retain the highest-voted answer."""
    by_thread = {}
    for row in rows:
        raw = str(row.get("url", ""))
        url = raw.split("?", 1)[0].split("#", 1)[0].rstrip("/")
        match = re.fullmatch(URLS[site], url)
        title = clean(row.get("title") or row.get("desc"))
        if not match or not title:
            continue
        key = match.groups()
        val = row.get("votes") if site == "zhihu" else row.get("likes")
        # These adapters sometimes emit 0 in place of missing counts.
        likes = count(val) or None
        if site == "zhihu" and "/question/" in url and "/answer/" not in url:
            likes = None
        author = clean(row.get("author_url") or row.get("author"))
        item = dict(site=site, title=title, url=url, likes=likes, _raw=raw, _author=author)
        if site=="zhihu":
            if count(row.get("comment_count")) is not None:
                item["comment_count"]=count(row["comment_count"])
            if row.get("excerpt"):
                item["excerpt"]=sample_text(row["excerpt"])
        if site == "xiaohongshu" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row.get("published_at", ""))):
            item["estimated_date"] = row["published_at"]
        prev = by_thread.get(key)
        if not prev or (likes or 0, "/answer/" in url) > (prev["likes"] or 0, "/answer/" in prev["url"]):
            by_thread[key] = item
    unique, seen = [], set()
    for item in sorted(by_thread.values(), key=lambda r: -(r["likes"] or 0)):
        author = item.pop("_author")
        title = re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", item["title"]).casefold())
        if author and title and (author, title) in seen:
            continue
        seen.add((author, title))
        item["id"] = f"{PREFIX[site]}{len(unique)+1:02d}"
        unique.append(item)
    return unique


def enrich(command, site, items, sample, comments, keyword=""):
    if not sample:
        return []
    failures = []
    aliases = {}
    if site == "zhihu":
        if comments:
            for row in choose_posts(items, keyword, sample):
                article = "/p/" in row["url"]
                try:
                    if article:
                        replies = opencli_comments(command, row["url"], comments)
                    else:
                        replies = run_cli(command, site, "answer-comments", row["url"],
                                          "--limit", str(comments), "--replies-limit", "0")
                    row["sample_comments"] = comments_for(replies, aliases, comments)
                    row["comment_status"] = "OK" if row["sample_comments"] else "NOT_VISIBLE"
                    if not row["sample_comments"]:
                        failures.append(f"{row['id']} comments NOT_VISIBLE")
                except RuntimeError as exc:
                    code = "AUTH_OR_ACCESS" if not article and str(exc) == "AUTH_REQUIRED" else str(exc)
                    row["comment_status"]=code
                    failures.append(f"{row['id']} comments {code}")
                    if code not in ("EMPTY_RESULT","COMMENTS_CLOSED"):
                        break
        return failures
    if site == "douyin":
        if comments:
            for row in choose_posts(items, keyword, sample):
                try:
                    texts = opencli_comments(command, row["url"], comments)
                    row["sample_comments"] = comments_for(texts, aliases, comments)
                    if not texts:
                        failures.append(f"{row['id']} comments NOT_VISIBLE")
                        break
                except RuntimeError as exc:
                    failures.append(f"{row['id']} comments {exc}")
                    break
        return failures
    available = [row for row in items if parse_qs(urlsplit(row["_raw"]).query).get("xsec_token")]
    for row in choose_posts(available, keyword, sample):
        qs = parse_qs(urlsplit(row["_raw"]).query)
        target = row["url"] + "?" + urlencode({k: qs[k][0] for k in ("xsec_token", "xsec_source") if qs.get(k)})
        action = "note"
        try:
            result = run_cli(command, site, action, target)
            data = {v.get("field"): v.get("value") for v in result}
            excerpt = sample_text(data.get("content"))
            if excerpt:
                row["excerpt"] = excerpt
            if count(data.get("comments")):
                row["comment_count"] = count(data["comments"])
            if comments and count(data.get("comments")) != 0:
                action = "comments"
                opts = ["--limit", str(comments)]
                replies = run_cli(command, site, action, target, *opts)
                row["sample_comments"] = comments_for(replies, aliases, comments)
        except RuntimeError as exc:
            failures.append(f"{row['id']} {action} {exc}")
            if str(exc) != "EMPTY_RESULT":
                break
    return failures


def fetch(command, site, args):
    try:
        if site == "zhihu":
            raw = zhihu_search(command, args.keyword, args.limit, getattr(args,"sampling","standard")=="expanded")
        else:
            raw = run_cli(command, site, "search", args.keyword, "--limit", str(args.limit))[:args.limit]
    except RuntimeError as exc:
        return {"status": str(exc)}, []
    items = normalize(site, raw)
    if not items:
        return {"status": "NO_VALID_CARDS" if raw else "EMPTY_RESULT", "returned": len(raw)}, []
    eligible = prefer_new(items, getattr(args, "recent", set()))
    skipped = len(items)-len(eligible)
    if site == "zhihu":
        eligible = [r for r in eligible if r.get("comment_count") != 0 and
                    ("/p/" in r["url"] or "/answer/" in r["url"])]
    failures = enrich(command, site, eligible, args.sample, args.comments, args.keyword)
    for item in items:
        item.pop("_raw")
    info = {"status": "OK", "returned": len(raw), "unique": len(items),
            "recent_skipped":skipped,
            "excerpts": sum("excerpt" in i for i in items),
            "sample_comments": sum(len(i.get("sample_comments", [])) for i in items)}
    if site == "zhihu":
        info["method"] = "visible_search"
        info["comment_candidates"] = len(eligible)
        info["comment_checks"] = {i["id"]:i["comment_status"] for i in items if "comment_status" in i}
    if failures:
        info["detail_errors"] = failures
    return info, items


def main():
    parser = argparse.ArgumentParser(description="三站关键词搜索，写入去重后的候选讨论。")
    parser.add_argument("keyword", type=lambda s: s.strip())
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--sites", nargs="+", choices=SITES, default=list(SITES))
    parser.add_argument("--profile", default=os.getenv("OPENCLI_PROFILE"))
    parser.add_argument("--limit", type=int, choices=range(1, 31), default=30)
    add_options(parser)
    parser.add_argument("--recent-file", type=Path, help=argparse.SUPPRESS)
    args = resolve(parser.parse_args())
    args.recent = set(json.loads(args.recent_file.read_text("utf-8"))) if args.recent_file else set()
    if not args.keyword or len(args.keyword) > 200 or "\0" in args.keyword:
        parser.error("请输入 1 至 200 个字符的关键词")
    if args.out.exists():
        parser.error("请为本次查询使用新文件，避免混用不同批次")
    command = opencli_command()
    if args.profile:
        command += ["--profile", args.profile]
    report = {"keyword": args.keyword, "time": datetime.now(CN).isoformat(timespec="seconds"),
              "sites": {}, "items": []}
    args.out.parent.mkdir(exist_ok=True, parents=True)
    for site in dict.fromkeys(args.sites):
        info, items = fetch(command, site, args)
        report["sites"][site] = info
        report["items"].extend(items)
        print(SITES[site], json.dumps(info, ensure_ascii=False), flush=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入 {len(report['items'])} 条候选，请读取输出 JSON 进行归类。")
    return 0 if report["items"] else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        sys.exit(str(exc))
