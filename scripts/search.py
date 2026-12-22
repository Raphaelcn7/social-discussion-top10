"""Run each selected platform once, using only its explicitly chosen session."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from accounts import load
from collect import CN, SITES
from rank import combine, read_json
from sampling import History, add_options, resolve, canonical, question_key
from setup_skill import state_dir


def plan(data, sites, once=None):
    groups = {}
    for site in sites:
        name = once if once is not None else data["active"][site]
        if name not in data["accounts"]:
            raise ValueError("指定别名尚未创建")
        groups.setdefault(name, [])
        if site not in groups[name]:
            groups[name].append(site)
    return groups


def invoke(name, item, sites, args, output):
    kind = item["kind"]
    command = [sys.executable,"-B","-X","utf8"]
    if kind == "browser":
        command += [Path(__file__).with_name("local_browser.py"),"--account",name]
        tail = ["search",args.keyword]
    elif kind == "opencli":
        command += [Path(__file__).with_name("collect.py"),"--profile",item["key"]]
        tail = [args.keyword]
    else:
        raise ValueError("此站使用 Agent 自带浏览器，请按 references/browser.md 读取")
    if getattr(args,"recent_file",None):
        command += ["--recent-file",str(args.recent_file)]
    if "zhihu" in sites and getattr(args,"zhihu_related",None):
        command += ["--reserve-zhihu"]
    if "zhihu" in sites and getattr(args,"previous_blank",False):
        command += ["--previous-blank"]
    command += ["--sampling",getattr(args,"sampling","standard"),
                "--sample",str(args.sample),"--comments",str(getattr(args,"comments",8)),
                "--out",output,"--limit",str(args.limit),"--sites",*sites,"--",*tail]
    result = subprocess.run(command)
    if result.returncode in (0,2) and output.exists():
        report = read_json(output)
        if set(report["sites"]) == set(sites) and report["keyword"] == args.keyword:
            return report
    return {"keyword":args.keyword,"time":datetime.now(CN).isoformat(timespec="seconds"),
            "items":[],"sites":{s:{"status":"UNAVAILABLE"} for s in sites}}


def supplement(report, data, args, history, related_history, tmp):
    """One explicit alternate query, sharing the primary Zhihu detail budget."""
    info = report["sites"].get("zhihu",{})
    if (not args.zhihu_related or info.get("status") not in ("OK","EMPTY_RESULT") or info.get("detail_stop")
            or (info["status"]=="OK" and info.get("confirmed_sources",args.sample)>=args.sample)
            or not args.comments):
        return None
    checks = list(info.get("comment_checks",{}).values())
    remaining = args.sample - len(checks)
    if remaining <= 0:
        return None
    excluded = {question_key(p) for p in report["items"] if p["site"]=="zhihu"}
    excluded.update(history.recent() | related_history.recent())
    blocked = tmp/"excluded.json"
    blocked.write_text(json.dumps(sorted(excluded)),encoding="utf-8")
    params = argparse.Namespace(keyword=args.zhihu_related,recent_file=blocked,previous_blank=checks[-1:]==["NOT_VISIBLE"],
                                sample=remaining,comments=args.comments,limit=args.limit,sampling="light")
    name = args.account if args.account is not None else data["active"]["zhihu"]
    extra = invoke(name,data["accounts"][name],["zhihu"],params,tmp/"extra.json")
    return combine([extra])


def main():
    parser=argparse.ArgumentParser(description="按各站所选账号检索")
    parser.add_argument("keyword",type=lambda s:s.strip())
    parser.add_argument("--account",help="仅本次查询使用该别名")
    parser.add_argument("--sites",nargs="+",choices=SITES,default=list(SITES))
    parser.add_argument("--limit",type=int,choices=range(1,31),default=30)
    add_options(parser)
    parser.add_argument("--history", type=Path, action="append", default=[])
    parser.add_argument("--zhihu-related",type=str.strip,help="用户指定的知乎补充词，仅扩展档来源不足时使用一次")
    parser.add_argument("--no-history", action="store_true", help="本次不读写自动历史索引")
    parser.add_argument("--revisit", action="store_true", help="允许抽查曾取到评论的帖子，仍标记重复")
    parser.add_argument("--out",type=Path,required=True)
    args=resolve(parser.parse_args())
    if not args.keyword or len(args.keyword)>200 or args.out.exists():
        parser.error("需要 1 至 200 字的关键词及新的输出路径")
    extra_path = args.out.with_name(args.out.stem+".zhihu-extra.json")
    if args.zhihu_related is not None and (
            args.sampling!="expanded" or "zhihu" not in args.sites or
            not 1 <= len(args.zhihu_related) <= 200 or "\0" in args.zhihu_related or
            canonical(args.keyword)==canonical(args.zhihu_related) or args.sample not in range(2,5)
            or not args.comments or extra_path.exists()):
        parser.error("知乎补搜需扩展档、独立补充词、2 至 4 个详情名额和新的输出路径")
    data=load()
    groups=plan(data,args.sites,args.account)
    manual=[s for name,sites in groups.items() if data["accounts"][name]["kind"]=="agent" for s in sites]
    if manual:
        parser.error("以下站点需要 Agent 浏览器采集，请用 --sites 仅查询其余站点再合并："+"、".join(manual))
    folder = None if args.no_history else state_dir() / "history"
    history = History(args.keyword,folder)
    related_history = History(args.zhihu_related,folder) if args.zhihu_related else None
    for f in args.history:
        history.seed(read_json(f))
    with tempfile.TemporaryDirectory(prefix="top10-") as tmp:
        recent = history.recent()
        if related_history:
            recent.update(related_history.recent())
        if recent and not args.revisit:
            args.recent_file = Path(tmp)/"recent.json"
            args.recent_file.write_text(json.dumps(sorted(recent)), encoding="utf-8")
        batches=[invoke(name,data["accounts"][name],sites,args,Path(tmp)/f"{i}.json")
                 for i,(name,sites) in enumerate(groups.items())]
        report=combine(batches)
        extra=supplement(report,data,args,history,related_history,Path(tmp))
    if not args.no_history or args.history:
        history.annotate(report)
    report["sampling"] = dict(posts=args.sample,comments=args.comments,skip_recent=not args.revisit)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open("x",encoding="utf-8") as out:
        json.dump(report,out,ensure_ascii=False,indent=2)
    if extra is not None:
        if not args.no_history or args.history:
            related_history.annotate(extra)
            history.annotate(extra)
        with extra_path.open("x",encoding="utf-8") as out:
            json.dump(extra,out,ensure_ascii=False,indent=2)
        related_history.save()
        print("知乎单列补搜",extra_path.name,json.dumps(extra["sites"],ensure_ascii=False))
    history.save()
    print(json.dumps(report["sites"],ensure_ascii=False))
    return 0 if report["items"] else 2


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, OSError) as exc:
        sys.exit(f"检索未完成，{exc}")
