"""Local account aliases. No cookies, login secrets, or automatic failover."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

from collect import SITES
from setup_skill import interpreter, prepare_browser, state_dir

DEFAULT = "默认"


def config_path():
    return state_dir() / "accounts.json"


def valid_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[\w][\w-]{0,23}", name):
        raise ValueError("请用 1 至 24 个汉字、字母、数字、下划线或短横线作别名")
    return name


def record(kind, key):
    if kind == "browser":
        if key != "profile" and not re.fullmatch("session-[0-9a-f]{32}", key):
            raise ValueError("专用浏览器编号无效")
    elif kind == "opencli":
        if not key or not re.fullmatch(r"[\w][\w.-]{0,127}", key):
            raise ValueError("请指定 OpenCLI 连接编号")
    elif kind != "agent" or key:
        raise ValueError("未知的账号类型")
    return {"kind":kind, "key":key}


def fresh(kind="browser", profile=None):
    key = "profile" if kind=="browser" else (profile or "")
    return {"accounts":{DEFAULT:record(kind,key)}, "active":dict.fromkeys(SITES,DEFAULT),
            "previous":None}


def load():
    path = config_path()
    if path.is_symlink():
        raise ValueError("账号配置不可使用符号链接")
    if not path.is_file():
        raise ValueError("尚未设置账号，请先按安装说明配置")
    data = json.loads(path.read_text(encoding="utf-8"))
    for name, item in data["accounts"].items():
        valid_name(name)
        record(item["kind"],item["key"])
    maps = [data["active"]]
    if data["previous"] is not None:
        maps.append(data["previous"])
    for mapping in maps:
        if set(mapping)!=set(SITES) or not all(n in data["accounts"] for n in mapping.values()):
            raise ValueError("账号选择记录无效，请检查本地配置")
    return data


def save(data):
    path = config_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(data,tmp,ensure_ascii=False,indent=2)
    os.replace(tmp.name,path)


def initialize(kind, profile=None):
    if not config_path().exists():
        save(fresh(kind,profile))
    return load()


def add(data,name,profile=None):
    valid_name(name)
    if name in data["accounts"]:
        raise ValueError("别名已存在，请直接切换或重新登录")
    item = record("opencli",profile) if profile else record("browser","session-"+secrets.token_hex(16))
    if item in data["accounts"].values():
        raise ValueError("该连接已有别名，请使用原别名")
    data["accounts"][name] = item


def select(data, name=None, sites=None):
    if name is None and not data["previous"]:
        raise ValueError("尚无可恢复的上一次选择")
    if name is not None and name not in data["accounts"]:
        raise ValueError("别名不存在，请先添加并由本人登录")
    current = data["active"]
    new = current.copy()
    for site in sites or SITES:
        new[site] = name if name is not None else data["previous"][site]
    if new != current:
        data["previous"], data["active"] = current, new


def rename(data, name, new):
    valid_name(new)
    if name not in data["accounts"] or new in data["accounts"]:
        raise ValueError("原别名不存在或新别名已占用")
    data["accounts"][new] = data["accounts"].pop(name)
    for mapping in (data["active"],data["previous"]):
        for site in mapping or {}:
            if mapping[site] == name:
                mapping[site] = new


def browser_dir(data, name):
    item = data["accounts"][name]
    if item["kind"] != "browser":
        raise ValueError("该别名没有独立浏览器目录")
    key = record(item["kind"],item["key"])["key"]
    return state_dir() / key


def summary(data):
    return {"aliases":{name:v["kind"] for name,v in data["accounts"].items()},
            "active":{SITES[k]:v for k,v in data["active"].items()},
            "can_go_back":bool(data["previous"]), "site_access":"not_tested"}


def main():
    parser = argparse.ArgumentParser(description="三平台热议榜账号选择")
    sub = parser.add_subparsers(dest="action",required=True)
    sub.add_parser("list")
    for cmd in ("add","login","use","back","rename"):
        p = sub.add_parser(cmd)
        if cmd != "back":
            p.add_argument("name")
        if cmd == "rename":
            p.add_argument("new")
        if cmd == "add":
            p.add_argument("--profile",help="绑定用户明确选定的已有 OpenCLI 连接")
        if cmd in ("login","use","back"):
            p.add_argument("--sites",nargs="+",choices=SITES,default=list(SITES))
    args=parser.parse_args()
    if not config_path().exists() and args.action=="list":
        print('{"aliases": {}, "active": {}, "site_access": "not_configured"}')
        return
    data=load()
    if args.action=="add":
        add(data,args.name,args.profile)
    elif args.action in ("use","back"):
        select(data,getattr(args,"name",None),args.sites)
    elif args.action=="rename":
        rename(data,args.name,args.new)
    elif args.action=="login":
        browser_dir(data,args.name)
        local=Path(__file__).with_name("local_browser.py")
        if not interpreter().exists() or not (state_dir()/"channel").exists():
            prepare_browser(local)
        return subprocess.call([interpreter(),"-B","-X","utf8",local,"login",
                                "--account",args.name,"--sites",*args.sites])
    if args.action!="list":
        save(data)
    print(json.dumps(summary(data),ensure_ascii=False))


if __name__=="__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"账号操作未完成，{exc}")
