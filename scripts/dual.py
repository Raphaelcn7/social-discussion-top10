"""Prepare reviewable evidence, then compute demand and opportunities offline."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import unicodedata

from collect import SITES, URLS, clean, sample_text
from rank import combine, escape, markdown, rank, read_json


def thread(site, url):
    match = re.fullmatch(URLS[site], url)
    if not match:
        raise ValueError("评论缺少有效原帖链接")
    return site, match.groups()


def prepare(batches, extras=()):
    """Only primary search batches enter the content denominator."""
    report = combine(batches)
    posts, lookup, comments, counts = {}, {}, [], Counter()
    seen, actors = {}, {}
    sources = []
    times = [datetime.fromisoformat(report[k]) for k in ("start", "time")]

    def add(post, primary):
        site, url = post["site"], post["url"]
        key = thread(site, url)
        if key not in lookup:
            pid = post["id"] if primary else f"S{len(posts)+1:03d}"
            lookup[key] = pid
            posts[pid] = dict(site=site, title=clean(post["title"]), url=url, primary=primary)
            if post.get("excerpt"):
                posts[pid]["excerpt"] = sample_text(post["excerpt"])
        pid = lookup[key]
        values = post.get("sample_comments", [])
        if not isinstance(values, list):
            raise ValueError(f"评论格式错误 {pid}")
        for value in values:
            if isinstance(value, str):
                value = {"text": value}
            if not isinstance(value, dict):
                raise ValueError(f"评论格式错误 {pid}")
            text = sample_text(value.get("text"))
            if not text:
                continue
            counts[site] += 1
            # Import tokens are batch-scoped. Never equate users across sites or runs.
            token = value.get("actor") if primary else None
            actor = None
            if token and re.fullmatch("[a-f0-9]{24}", token):
                actor = actors.setdefault((site, token), f"A{len(actors)+1:04d}")
            norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold())
            authors = seen.setdefault((pid, norm), set())
            if authors and (not actor or None in authors or actor in authors):
                continue
            authors.add(actor)
            comments.append(dict(id=f"C{len(comments)+1:04d}", parent=pid, text=text, actor=actor,
                                 reply=bool(value.get("reply")), extra=not primary,
                                 seen_before=value.get("seen_before") if primary else None))

    for row in report["items"]:
        add(row, True)
    for extra in extras:
        batch = combine([extra])
        times.append(datetime.fromisoformat(batch["time"]))
        if (max(times)-min(times)).total_seconds() > 3600:
            raise ValueError("补充评论须来自同一轮检索，一小时内")
        checks = {}
        for site, info in batch["sites"].items():
            checks[site] = {"status":info["status"],"stop":info.get("detail_stop"),
                            "checked":len(info["comment_checks"]) if "comment_checks" in info else None,
                            "comments":sum(len(r.get("sample_comments",[])) for r in batch["items"] if r["site"]==site)}
        sources.append(dict(keyword=batch["keyword"],time=batch["time"],checks=checks))
        for row in batch["items"]:
            if row.get("sample_comments"):
                add(row, False)
    # No raw comments, authors or private adapter fields in the ranking input.
    fields = ("site", "id", "url", "likes", "comment_count", "excerpt", "title", "selection_reason", "comment_status")
    report["items"] = [{k: row[k] for k in fields if k in row} for row in report["items"]]
    return dict(report=report, posts=posts, comments=comments, raw=dict(counts), supplements=sources)


def require_text(value, where):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"缺少说明 {where}")
    return clean(value, 260)


def analyse(bundle, labels):
    report = bundle["report"]
    checked = combine([report])
    checked["start"] = report["start"]
    result = rank(checked, labels)
    posts = bundle["posts"]
    evidence = {}
    retained = {k for group in labels["topics"].values() for k in group}
    for pid, post in posts.items():
        thread(post["site"], post["url"])
        if post["primary"]:
            evidence[pid] = dict(parent=pid, actor=None, extra=False)
    coverage = {}
    for site in SITES:
        rows = [c for c in bundle["comments"] if posts[c["parent"]]["site"] == site]
        coverage[site] = dict(raw=bundle["raw"].get(site, 0), unique=len(rows),
                              posts=len({c["parent"] for c in rows}), extra=sum(c["extra"] for c in rows))
    for c in bundle["comments"]:
        if c["id"] in evidence or not re.fullmatch("C[0-9]+", c["id"]):
            raise ValueError("评论编号错误")
        evidence[c["id"]] = c
    used = set()

    def take(ids):
        if not isinstance(ids, list) or not ids:
            raise ValueError("组内须列出证据编号")
        for key in ids:
            if key in used or key not in evidence:
                raise ValueError(f"需求证据重复或不存在 {key}")
            used.add(key)

    needs = labels["needs"]
    ignore = labels["ignore"]
    if not isinstance(needs, dict) or not isinstance(ignore, dict):
        raise ValueError("needs 和 ignore 都应为对象")
    for reason, ids in ignore.items():
        require_text(reason, "忽略原因")
        take(ids)
    demand, names = [], set()
    for name, group in needs.items():
        key = re.sub(r"[\W_]", "", name.casefold())
        if not key or key in names:
            raise ValueError(f"需求名称为空或重复 {name}")
        names.add(key)
        ids = group["ids"]
        take(ids)
        signals = [evidence[k] for k in ids]
        parents = list(dict.fromkeys(c["parent"] for c in signals))
        actors = {c["actor"] for c in signals if c["actor"]}
        unknown = sum(not c["actor"] for c in signals)
        sites = Counter(posts[c["parent"]]["site"] for c in signals)
        ncomments = sum(k.startswith("C") for k in ids)
        answers, related = group["answers"], group["related"]
        if not isinstance(answers, dict) or not isinstance(related, list):
            raise ValueError("answers 须为编号到依据的映射，related 须为数组")
        if set(answers) & set(related) or len(set(related)) != len(related):
            raise ValueError("同一需求的解答与相关线索不可重复")
        for pid in [*answers, *related]:
            if pid not in retained:
                raise ValueError(f"解答或线索不属于有效内容 {pid}")
            if pid in answers:
                if not posts[pid].get("excerpt"):
                    raise ValueError(f"未读到正文，只能列为相关线索 {pid}")
                require_text(answers[pid], pid)
        n = len(actors) + unknown
        breadth = len(parents)
        concentration = max(Counter(c["parent"] for c in signals).values())
        if n < 2 or breadth < 2:
            priority = "单帖或孤例"
        elif concentration / len(ids) > 0.7 or sum(c["extra"] for c in signals) > len(ids) / 2:
            priority = "需扩样"
        elif answers or len(related) >= breadth:
            priority = "可做差异化"
        else:
            priority = "优先核实"
        demand.append(dict(topic=name, ids=ids, count=n, mentions=len(ids), comments=ncomments,
                           new_comments=sum(c.get("seen_before") is False for c in signals),
                           repeat_comments=sum(c.get("seen_before") is True for c in signals),
                           askers=len(actors) if not unknown else None, known=len(actors), unknown=unknown,
                           threads=breadth, sites=dict(sites), extra=sum(c["extra"] for c in signals),
                           concentration=concentration, priority=priority, answers=answers, related=related,
                           angle=require_text(group["angle"], name), caveat=require_text(group["caveat"], name),
                           sources=[dict(id=p, site=posts[p]["site"], url=posts[p]["url"],
                                         title=posts[p]["title"]) for p in parents]))
    if used != set(evidence):
        raise ValueError(f"还有未审核的标题或评论 {sorted(set(evidence)-used)}")
    demand.sort(key=lambda d: (-d["count"], -d["threads"], -len(d["sites"]), d["topic"]))
    for i, d in enumerate(demand, 1):
        d["rank"] = i
    order = ["优先核实", "可做差异化", "需扩样"]
    prospects = [d for d in demand if d["priority"] in order]
    prospects.sort(key=lambda d: (order.index(d["priority"]), -d["threads"], -d["count"], d["rank"]))
    asked = {k for d in demand for k in d["ids"] if k.startswith("C")}
    def metrics(rows):
        qs = [r for r in rows if r["id"] in asked]
        return dict(comments=len(rows), questions=len(qs), posts=len({r["parent"] for r in rows}),
                    asking_posts=len({r["parent"] for r in qs}),
                    rate=round(100*len(qs)/len(rows),2) if rows else None)
    comments = bundle["comments"]
    quality = dict(all=metrics(comments), primary=metrics([c for c in comments if not c["extra"]]),
                   extra=metrics([c for c in comments if c["extra"]]),
                   by_site={s:metrics([c for c in comments if posts[c["parent"]]["site"]==s]) for s in SITES},
                   by_post={p:metrics([c for c in comments if c["parent"]==p])
                            for p in dict.fromkeys(c["parent"] for c in comments)})
    result.update(coverage=coverage, supplements=bundle["supplements"], demands=demand[:10],
                  quality=quality,
                  demand_count=len(demand), opportunities=prospects[:5],
                  questions=sum(d["comments"] for d in demand),
                  post_questions=sum(d["mentions"]-d["comments"] for d in demand),
                  read_bodies=sum(bool(posts[p].get("excerpt")) for p in retained),
                  evidence_links={pid:post["url"] for pid, post in posts.items()})
    return result


def render(result):
    old = markdown(result).split("\n", 1)[1]
    title = f"# {escape(result['keyword'])} · 双榜与选题机会"
    lines = [title, "", "## 内容热度榜", old, "## 用户需求榜", ""]
    for site, name in SITES.items():
        c = result["coverage"][site]
        metric = result["quality"]["by_site"][site]
        info = (f"评论 {c['raw']} 条，去重后 {c['unique']} 条，覆盖 {c['posts']} 帖，"
                f"其中 {c['extra']} 条来自补充样本。") if c["raw"] else "未取得评论，无法判断评论区需求。"
        site_info = result["sites"].get(site,{})
        if "new_texts" in site_info and c["raw"]:
            info += f"本轮主样本中，同帖同文首次收录 {site_info['new_texts']} 条，历史重复 {site_info['repeat_texts']} 条。"
        if site_info.get("recent_skipped"):
                info += f"跳过近期已检查的 {site_info['recent_skipped']} 帖。"
        if metric["comments"]:
            info += f"有效提问 {metric['questions']} 条（{metric['rate']:.1f}%），来自 {metric['asking_posts']} 帖。"
        lines.append(f"- {name}　{info}")
    for supplement in result["supplements"]:
        lines.append(f"- 补充来源　{escape(supplement['keyword'])}，{escape(supplement['time'])}。只补充评论。")
        for site, info in supplement.get("checks",{}).items():
            state = info["stop"] or info["status"]
            message = {"OK":"检索成功","EMPTY_RESULT":"未返回结果","ACCESS_DENIED":"访问受限",
                       "AUTH_REQUIRED":"需登录","AUTH_OR_ACCESS":"登录或权限受限",
                       "SECURITY_BLOCK":"需验证","RATE_LIMITED":"限流","UNAVAILABLE":"无法确认页面",
                       "REPEATED_NOT_VISIBLE":"连续两帖评论不可见，已停止"}.get(state,escape(state))
            checked = f"检查 {info['checked']} 帖，" if info["checked"] is not None else ""
            lines.append(f"  - {SITES[site]}　{checked}取得 {info['comments']} 条原始评论。{message}。")
    extra = result["quality"].get("extra")
    if extra and extra["comments"]:
        lines += ["",f"补充样本提问率为 {extra['questions']}/{extra['comments']}（{extra['rate']:.1f}%），不计入主样本提问率。"]
    q = result["quality"]["primary"]
    if q["comments"]:
        lines += ["", f"主样本提问率为 {q['questions']}/{q['comments']}（{q['rate']:.1f}%）。"
                  f"有评论的 {q['posts']} 帖中，{q['asking_posts']} 帖出现有效提问。"
                  "分母包含夸赞和闲聊等全部去重评论，直接提问帖另计。"]
    lines += ["", f"识别出 {result['questions']} 条提问或求助评论、{result['post_questions']} 条直接提问帖，"
              f"合并为 {result['demand_count']} 类需求，最多展示前十。" if result["demands"]
              else "没有可核实的求助或提问，暂不排名。"]
    if result["demands"]:
        lines += ["", "| 排名 | 大家在问什么 | 去重频次 | 评论 / 提问帖 | 站内独立提问账号 | 覆盖帖数及来源 |",
                  "| ---: | --- | ---: | ---: | --- | --- |"]
    for d in result["demands"]:
        people = str(d["askers"]) if d["askers"] is not None else (f"已识别 {d['known']}，其余未知" if d["known"] else "未知")
        links = " ".join(f"[{SITES[s['site']]} {s['id']}]({s['url'].replace('/search_result/', '/explore/')})" for s in d["sources"][:4])
        extra = f"（含补样 {d['extra']} 条）" if d["extra"] else ""
        if d["repeat_comments"]:
            extra += f"（含历史重复评论 {d['repeat_comments']} 条）"
        lines.append(f"| {d['rank']} | {escape(d['topic'])}{extra} | {d['count']} | {d['comments']} / "
                     f"{d['mentions']-d['comments']} | {people} | {d['threads']} 帖 · {links} |")
    lines += ["", "同帖相同文本在无法区分账号时合并，可能少计。每条只取一个主要诉求。能识别的站内同一账号每类计一次，"
              "其余按去重记录计，不能据此推算人数。频次相同先看覆盖帖数，再看平台数。点赞不参与需求排名。",
              "", "## 选题机会", "",
              f"纳入内容中有 {result['read_bodies']} 篇读到了正文片段。以下是创作建议，未见解答也可能是正文覆盖不足。"]
    if not result["opportunities"]:
        lines += ["", "没有足够的跨帖重复提问，暂不推断选题缺口。"]
    for d in result["opportunities"]:
        lines += ["", f"### {escape(d['topic'])} · {d['priority']}", "",
                  f"{d['count']} 次，覆盖 {d['threads']} 帖，单帖最多 {d['concentration']} 条。"
                  f"确认解答 {len(d['answers'])} 篇，相关线索 {len(d['related'])} 篇。{escape(d['caveat'])}", "",
                  f"**建议写法**　{escape(d['angle'])}"]
        for pid, note in d["answers"].items():
            url = result["evidence_links"][pid].replace("/search_result/", "/explore/")
            lines += ["", f"- [{pid}]({url})　{escape(note)}"]
        if d["related"]:
            links = " ".join(f"[{p}]({result['evidence_links'][p].replace('/search_result/', '/explore/')})"
                             for p in d["related"])
            lines += ["", f"相关线索　{links}"]
    return "\n".join(lines) + "\n"


def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        f.write(text)


def main():
    parser = argparse.ArgumentParser(description="整理评论证据，生成双榜与选题机会")
    modes = parser.add_subparsers(required=True, dest="mode")
    first = modes.add_parser("prepare")
    first.add_argument("data", type=Path, nargs="+")
    first.add_argument("--extra", action="append", type=Path, default=[])
    first.add_argument("--out", type=Path, required=True)
    last = modes.add_parser("rank")
    last.add_argument("evidence", type=Path)
    last.add_argument("labels", type=Path)
    last.add_argument("--out", type=Path, required=True)
    last.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.mode == "prepare":
        data = prepare([read_json(p) for p in args.data], [read_json(p) for p in args.extra])
        save(args.out, json.dumps(data, ensure_ascii=False, indent=2))
        print(len(data["report"]["items"]), "条主样本，", len(data["comments"]), "条去重评论")
    else:
        result = analyse(read_json(args.evidence), read_json(args.labels))
        save(args.out, render(result))
        if args.json:
            save(args.json, json.dumps(result, ensure_ascii=False, indent=2))
        print(len(result["top"]), "项内容，", len(result["demands"]), "项需求，",
              len(result["opportunities"]), "项选题机会")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        sys.exit(f"双榜处理失败，{exc}")
