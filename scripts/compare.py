"""Compare already reviewed rounds, without contacting platforms or changing local history."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys

from dual import analyse, save, thread
from rank import escape, read_json
from sampling import canonical, comment_key, post_key
from collect import SITES


def compare(rounds, aliases=None):
    labels = aliases or {}
    if not isinstance(labels, dict) or not all(isinstance(v,str) and v.strip() for v in labels.values()):
        raise ValueError("同义需求表必须是需求名到统一名称的映射")
    if len(rounds)<2:
        raise ValueError("至少需要两轮样本")
    names = {name for _, groups in rounds for name in groups["needs"]}
    if set(labels)-names:
        raise ValueError("同义需求表含有未知的需求名")
    keyword = rounds[0][0]["report"]["keyword"]
    seen, found, topics, stats = set(), {}, {}, []
    previous = None
    for index, (ev, groups) in enumerate(rounds,1):
        outcome = analyse(ev,groups)
        if canonical(outcome["keyword"]) != canonical(keyword):
            raise ValueError("不同关键词不能直接合并")
        when = datetime.fromisoformat(outcome["time"])
        if not when.tzinfo or (previous and when <= previous):
            raise ValueError("请按实际采集时间从早到晚传入不同批次")
        previous = when
        posts = ev["posts"]
        comments = {c["id"]:c for c in ev["comments"]}
        def identity(k):
            if k in comments:
                c = comments[k]
                p = posts[c["parent"]]
                return ("comment", comment_key(p,c["text"])), post_key(p), p["site"]
            p=posts[k]
            return ("post",thread(p["site"],p["url"])),post_key(p),p["site"]
        current = {identity(k)[0] for k in comments}
        first, added = [], Counter()
        for title, group in groups["needs"].items():
            name = labels.get(title,title).strip()
            if name not in topics:
                first.append(name)
                topics[name] = dict(topic=name,first_round=index,comment_count=0,post_count=0,
                                    parents=set(),sites=set(),added_by_round=[0]*len(rounds))
            t = topics[name]
            for k in group["ids"]:
                key, parent, site = identity(k)
                if key in found:
                    if found[key] != name:
                        raise ValueError(f"相同证据被归入不同需求，请核对同义表或标注：{found[key]} / {name}")
                    continue
                found[key] = name
                added[key[0]] += 1
                t["comment_count" if key[0]=="comment" else "post_count"] += 1
                t["parents"].add(parent)
                t["sites"].add(site)
                t["added_by_round"][index-1] += 1
        counts = Counter(identity(k)[2] for k in comments)
        stats.append(dict(round=index,time=outcome["time"],candidates=len(ev["report"]["items"]),
                          comments=len(comments),by_site=dict(counts),fresh=len(current-seen),
                          primary=outcome["quality"]["primary"],
                          repeated=len(current & seen),questions=outcome["questions"],
                          post_questions=outcome["post_questions"],new_questions=added["comment"],
                          new_posts=added["post"],first_topics=first))
        seen.update(current)
    for t in topics.values():
        t["threads"]=len(t.pop("parents"))
        t["sites"]=sorted(t["sites"])
        t["total"]=t["post_count"]+t["comment_count"]
    ranked = sorted(topics.values(),key=lambda t:(-t["total"],-t["threads"],-len(t["sites"]),t["topic"]))
    return dict(keyword=keyword,rounds=stats,unique_texts=len(seen),distinct_questions=len(found),topics=ranked)


def render(data):
    lines = [f"# {escape(data['keyword'])} · 跨轮复核", "",
             "| 轮次 | 主样本 | 评论（含补查） | 主样本提问率 | 首次收录 / 重复文本 | 提问评论 / 提问帖 | 新增提问证据 | 首次出现的需求 |",
             "| --- | ---: | --- | ---: | ---: | ---: | ---: | --- |"]
    for r in data["rounds"]:
        sites = "、".join(f"{SITES[k]} {n}" for k,n in r["by_site"].items())
        names = "、".join(map(escape,r["first_topics"])) or "无"
        p = r["primary"]
        rate = f"{p['questions']}/{p['comments']}（{p['rate']:.1f}%）" if p["comments"] else "未取得"
        lines.append(f"| {r['round']} · {r['time'][:16].replace('T',' ')} | {r['candidates']} | {sites or '未取得'} | "
                     f"{rate} | {r['fresh']} / {r['repeated']} | {r['questions']} / {r['post_questions']} | "
                     f"{r['new_questions']+r['new_posts']} | {names} |")
    lines += ["", f"共 {data['unique_texts']} 条同帖去重文本，{data['distinct_questions']} 条独立提问证据（含直接提问帖）。"
              "按同帖同文、同一问题合并。同文不同人可能被合并，不能换算为提问人数。"
              "首次出现以本次传入的样本和同义归类为准，不能推断发布日期。",
              "", "| 需求 | 提问评论 | 提问帖 | 覆盖帖子 | 逐轮新增证据 |",
              "| --- | ---: | ---: | ---: | --- |"]
    for t in data["topics"][:10]:
        added = " / ".join(map(str,t["added_by_round"]))
        lines.append(f"| {escape(t['topic'])} | {t['comment_count']} | {t['post_count']} | {t['threads']} | {added} |")
    return "\n".join(lines)+"\n"


def main():
    p=argparse.ArgumentParser(description="离线复核多次检索的评论、提问证据和首次出现的需求")
    p.add_argument("--run",nargs=2,type=Path,action="append",required=True,metavar=("EVIDENCE","LABELS"))
    p.add_argument("--aliases",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--json",type=Path)
    args=p.parse_args()
    result=compare([(read_json(a),read_json(b)) for a,b in args.run],
                   read_json(args.aliases) if args.aliases else {})
    save(args.out,render(result))
    if args.json:
        save(args.json,json.dumps(result,ensure_ascii=False,indent=2))
    print(len(result["rounds"]),"轮，",result["unique_texts"],"条同帖去重文本，",len(result["topics"]),"类需求")


if __name__=="__main__":
    try:
        main()
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as exc:
        sys.exit(f"对比失败，{exc}")
