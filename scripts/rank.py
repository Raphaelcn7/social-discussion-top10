"""Validate semantic assignments and score the selected discussions."""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from collect import PREFIX, SITES, URLS, clean


def read_json(path):
    def no_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"重复的 JSON 键 {key}")
            obj[key] = value
        return obj
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=no_duplicates)


def combine(batches):
    report = {"keyword": batches[0]["keyword"], "sites": {}, "items": []}
    times, ids, threads = [], set(), set()
    for batch in batches:
        if batch["keyword"] != report["keyword"]:
            raise ValueError("关键词不同，请分开统计")
        times.append(datetime.fromisoformat(batch["time"]))
        for site, status in batch["sites"].items():
            if site not in SITES:
                raise ValueError(f"未知平台 {site}")
            previous = report["sites"].get(site)
            if previous and previous["status"] == "OK":
                if status["status"] == "OK":
                    raise ValueError(f"平台重复 {site}，请只保留一次成功的结果")
                continue
            report["sites"][site] = status
        for row in batch["items"]:
            site, key = row["site"], row["id"]
            if batch["sites"][site]["status"] != "OK":
                raise ValueError(f"未成功采集的平台有数据 {site}")
            match = re.fullmatch(URLS[site], row["url"])
            if not match or not re.fullmatch(PREFIX[site] + r"\d+", key):
                raise ValueError(f"条目链接或编号错误 {key}")
            thread = (site, match.groups())
            if key in ids or thread in threads:
                raise ValueError(f"重复的编号或原帖 {key}")
            if row["likes"] is not None and (type(row["likes"]) is not int or row["likes"] < 0):
                raise ValueError(f"互动数无效 {key}")
            ids.add(key)
            threads.add(thread)
            report["items"].append(row)
    if (max(times) - min(times)).total_seconds() > 3600:
        raise ValueError("各次搜索间隔超过一小时，请为同一轮检索重新采集")
    report["time"] = max(times).isoformat(timespec="seconds")
    report["start"] = min(times).isoformat(timespec="seconds")
    return report


def assignments(rows, labels):
    groups = labels["topics"]
    exclude = labels.get("exclude", {})
    if not isinstance(groups, dict) or not isinstance(exclude, dict):
        raise ValueError("topics 和 exclude 都应为对象")
    expected = {i["id"] for i in rows}
    assigned = set()
    for key, reason in exclude.items():
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"缺少排除理由 {key}")
        assigned.add(key)
    names = set()
    for name, members in groups.items():
        norm = re.sub(r"[\W_]", "", name.casefold())
        if not norm or norm in names or not isinstance(members, list) or not members:
            raise ValueError(f"话题为空、重复或没有成员 {name}")
        names.add(norm)
        for key in members:
            if key in assigned:
                raise ValueError(f"一条讨论被重复使用 {key}")
            assigned.add(key)
    if expected != assigned:
        raise ValueError(f"漏分 {sorted(expected - assigned)}，无来源 {sorted(assigned - expected)}")
    return groups


def weights(pool):
    """Midrank of observed counts, unit baseline for every relevant thread."""
    hist = Counter(row["likes"] for row in pool if row["likes"] is not None)
    total = sum(hist.values())
    below = 0
    points = {None: 1.0}
    for value, size in sorted(hist.items()):
        points[value] = 1 + 2 * (below + size / 2) / total
        below += size
    denom = sum(points[row["likes"]] for row in pool)
    confidence = min(1.0, len(pool) / 10)
    return {row["id"]: confidence * points[row["likes"]] / denom for row in pool}


def rank(report, labels):
    rows = report["items"]
    groups = assignments(rows, labels)
    notes = labels.get("notes", {})
    if not isinstance(notes, dict) or any(k not in groups or not isinstance(v,str) for k,v in notes.items()):
        raise ValueError("notes 需使用与 topics 相同的话题名及文字摘要")
    by_id = {r["id"]: r for r in rows}
    pools = defaultdict(list)
    for keys in groups.values():
        for key in keys:
            pools[by_id[key]["site"]].append(by_id[key])
    values = {}
    for pool in pools.values():
        values.update(weights(pool))
    ranked = []
    for name, keys in groups.items():
        members = [by_id[k] for k in keys]
        counts = Counter(r["site"] for r in members)
        sources = []
        for site in SITES:
            candidates = [r for r in members if r["site"] == site]
            if candidates:
                best = max(candidates, key=lambda r: (r["likes"] or 0, bool(r.get("excerpt")), r["id"]))
                sources.append({k: best[k] for k in ("id", "site", "title", "url", "likes", "comment_count") if k in best})
        score = sum(values[k] for k in sorted(keys)) / sum(values.values()) * 100
        ranked.append(dict(topic=name, note=notes.get(name,""), score=score, counts=dict(counts), ids=sorted(keys), sources=sources))
    ranked.sort(key=lambda t: (-round(t["score"], 10), -len(t["counts"]), -len(t["ids"]), t["topic"]))
    for index, entry in enumerate(ranked, 1):
        entry.update(rank=index, score=round(entry["score"], 2))
    result = dict(keyword=report["keyword"], time=report["time"], start=report.get("start",report["time"]), sites=report["sites"],
                  accepted={site: len(pool) for site, pool in pools.items()},
                  observed={site: sum(i["likes"] is not None for i in pool) for site, pool in pools.items()},
                  excluded=len(rows)-len(values), topic_count=len(ranked), top=ranked[:10])
    return result


def escape(text):
    return re.sub(r"([\\|\[\]*_\x60<>])", r"\\\1", clean(text, 260))


def markdown(result):
    begin, end = [result[k][:16].replace("T", " ") for k in ("start","time")]
    span = begin if begin == end else f"{begin} 至 {end}"
    platforms = "、".join(SITES[s] for s in SITES if result["accepted"].get(s))
    heading = "热议话题前十" if len(result["top"]) == 10 else "热议话题"
    scope = platforms + heading if platforms else "未取得有效讨论"
    lines = [f"# {escape(result['keyword'])} · {scope}", "",
             f"检索于 {span}（北京时间）。站内综合搜索，未限定发布日期。", ""]
    for site, name in SITES.items():
        status = result["sites"].get(site, {}).get("status", "未查询")
        if status == "OK":
            info = result["sites"][site]
            n = result["accepted"].get(site, 0)
            obs = result["observed"].get(site, 0)
            msg = f"返回 {info['returned']} 条，去重后 {info['unique']} 条，纳入 {n} 条，其中 {obs} 条有互动数。"
            if info.get("method") in ("browser","visible_search"):
                msg += "依据站内搜索页可见内容。"
            if site == "douyin":
                msg += "未分析视频画面。"
            source = "读取搜索页摘要" if site=="zhihu" else "抽查正文"
            msg += f"{source} {info['excerpts']} 篇、评论 {info['sample_comments']} 条。"
            if info.get("comment_candidates") == 0:
                msg += "没有可抽查的新来源，未请求评论。"
            elif info.get("comment_checks"):
                checks = info["comment_checks"]
                msg += f"检查 {len(checks)} 个评论区，{sum(v=='OK' for v in checks.values())} 个读到正文。"
            errors = info.get("detail_errors", [])
            if site=="zhihu" or (site=="douyin" and "comment_checks" in info):
                for code, label in (("EMPTY_RESULT","未返回公开评论"),("COMMENTS_CLOSED","评论已关闭"),
                                    ("NOT_VISIBLE","评论正文不可见")):
                    n = sum(e.endswith("comments "+code) for e in errors)
                    if n:
                        msg += f"{n} 篇{label}。"
                errors = [e for e in errors if not e.endswith(("comments EMPTY_RESULT","comments COMMENTS_CLOSED","comments NOT_VISIBLE"))]
                if info.get("detail_stop")=="REPEATED_NOT_VISIBLE":
                    msg += "连续两帖未见评论正文，已停止该站详情读取。"
                elif info.get("detail_stop") in ("UNAVAILABLE","TIMEOUT","BAD_RESPONSE"):
                    msg += "页面或响应无法确认，已停止该站详情读取。"
            for code, detail in (("SECURITY_BLOCK", "需验证"), ("AUTH_REQUIRED","需登录"),
                                 ("RATE_LIMITED","限流"), ("NOT_VISIBLE","后续帖子评论不可见" if info["sample_comments"] else "未见可读取的评论"),
                                 ("ACCESS_DENIED","访问受限"), ("AUTH_OR_ACCESS","评论接口登录或权限受限")):
                if any(e.endswith(code) for e in errors):
                    msg += f"{detail}，已停止该站详情读取。"
            if any(not e.endswith("comments EMPTY_RESULT") for e in errors):
                msg += "部分详情未取到。"
            elif errors:
                msg += f"有 {len(errors)} 篇抽查内容未返回评论。"
        else:
            msg = {"AUTH_REQUIRED": "需登录", "SECURITY_BLOCK": "需平台验证",
                   "ACCESS_DENIED":"访问受限","PAGE_NOT_READY":"未见可识别的搜索结果，登录状态未定",
                   "RATE_LIMITED": "限流", "TIMEOUT": "超时", "BRIDGE_OFFLINE": "浏览器未连接",
                   "PROFILE_NEEDED": "需指定浏览器配置", "EMPTY_RESULT": "未返回结果",
                   "UNAVAILABLE": "当前环境无法读取", "NO_VALID_CARDS": "无可核实的原帖"}.get(status, escape(status)) + "，未计入。"
        lines.append(f"- {name}　{msg}")
    accepted = sum(result["accepted"].values())
    lines += ["", f"去重后共 {accepted + result['excluded']} 条，排除 {result['excluded']} 条，纳入 {accepted} 条，归入 {result['topic_count']} 个话题。"]
    if not result["top"]:
        return "\n".join(lines + ["", "没有可核实的相关讨论，本次不排名。", ""])
    lines += ["", "| 排名 | 热议话题 | 热度占比 | 独立讨论 | 代表来源及互动 |",
              "| ---: | --- | ---: | --- | --- |"]
    for t in result["top"]:
        counts = "、".join(f"{SITES[s]} {t['counts'][s]}" for s in SITES if s in t["counts"])
        links = []
        for row in t["sources"]:
            metric = "赞同" if row["site"] == "zhihu" else "赞"
            signal = f"{row['likes']:,} {metric}" if row["likes"] is not None else "互动数未知"
            if row.get("comment_count") is not None:
                signal += f"，{row['comment_count']:,} 评论"
            label = escape(row["title"][:32] + ("…" if len(row["title"]) > 32 else ""))
            url = row["url"].replace("/search_result/", "/explore/")
            links.append(f"[{SITES[row['site']]} · {label}]({url})（{signal}）")
        theme = escape(t["topic"])
        if t["note"]:
            theme = f"**{theme}**<br>{escape(t['note'])}"
        lines.append(f"| {t['rank']} | {theme} | {t['score']:.2f}% | {counts} | {'<br>'.join(links)} |")
    method = "每条独立讨论计 1 分，按站内点赞或赞同的百分位加 0 至 2 分。互动数未知时只计基础分。"
    if len(result["accepted"]) > 1:
        method += "各平台先分别计算话题分数占比，有效样本少于 10 条的平台按条数比例降权，再汇总归一化。"
    if result["accepted"].get("zhihu"):
        method += "知乎同一问题只计一次。"
    note = "热度占比按全部入选话题计算，仅反映本次搜索样本。抽查评论不参与计分。互动数可能由平台简写换算。"
    if result["accepted"].get("xiaohongshu"):
        note += "小红书链接已去除临时参数，若无法直达，可用笔记标题在站内检索。"
    lines += ["", method, "", note, ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="检查归类，计算三站热议话题榜。")
    parser.add_argument("data", type=Path)
    parser.add_argument("labels", type=Path)
    parser.add_argument("--add", type=Path, nargs="*", default=[])
    parser.add_argument("--out", type=Path, help="同时保存 Markdown 榜单")
    parser.add_argument("--json", type=Path, help="同时保存可复核的榜单数据")
    args = parser.parse_args()
    report = combine([read_json(p) for p in [args.data, *args.add]])
    result = rank(report, read_json(args.labels))
    text = markdown(result)
    for path, content in [(args.out, text), (args.json, json.dumps(result, ensure_ascii=False, indent=2))]:
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as file:
                file.write(content)
    print(text)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        sys.exit(f"无法排行，{exc}")
