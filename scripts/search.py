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
    command += ["--sample",str(args.sample),"--comments",str(getattr(args,"comments",8)),
                "--out",output,"--limit",str(args.limit),"--sites",*sites,"--",*tail]
    result = subprocess.run(command)
    if result.returncode in (0,2) and output.exists():
        report = read_json(output)
        if set(report["sites"]) == set(sites) and report["keyword"] == args.keyword:
            return report
    return {"keyword":args.keyword,"time":datetime.now(CN).isoformat(timespec="seconds"),
            "items":[],"sites":{s:{"status":"UNAVAILABLE"} for s in sites}}


def main():
    parser=argparse.ArgumentParser(description="按各站所选账号检索")
    parser.add_argument("keyword",type=lambda s:s.strip())
    parser.add_argument("--account",help="仅本次查询使用该别名")
    parser.add_argument("--sites",nargs="+",choices=SITES,default=list(SITES))
    parser.add_argument("--limit",type=int,choices=range(1,31),default=30)
    parser.add_argument("--sample",type=int,choices=range(6),default=2)
    parser.add_argument("--comments",type=int,choices=range(11),default=8)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if not args.keyword or len(args.keyword)>200 or args.out.exists():
        parser.error("需要 1 至 200 字的关键词及新的输出路径")
    data=load()
    groups=plan(data,args.sites,args.account)
    manual=[s for name,sites in groups.items() if data["accounts"][name]["kind"]=="agent" for s in sites]
    if manual:
        parser.error("以下站点需要 Agent 浏览器采集，请用 --sites 仅查询其余站点再合并："+"、".join(manual))
    with tempfile.TemporaryDirectory(prefix="top10-") as tmp:
        batches=[invoke(name,data["accounts"][name],sites,args,Path(tmp)/f"{i}.json")
                 for i,(name,sites) in enumerate(groups.items())]
        report=combine(batches)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open("x",encoding="utf-8") as out:
        json.dump(report,out,ensure_ascii=False,indent=2)
    print(json.dumps(report["sites"],ensure_ascii=False))
    return 0 if report["items"] else 2


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, OSError) as exc:
        sys.exit(f"检索未完成，{exc}")
