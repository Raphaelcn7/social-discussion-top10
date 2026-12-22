"""Offline import of visible search cards gathered by an authorized browser agent."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from collect import CN, SITES, normalize, comments_for, sample_text
from rank import read_json


def convert(data):
    keyword = data["keyword"]
    if not isinstance(keyword, str) or not keyword.strip():
        raise ValueError("缺少关键词")
    stamp = datetime.fromisoformat(data["time"].replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("检索时间需包含时区")
    report = {"keyword": keyword.strip(), "time": stamp.astimezone(CN).isoformat(timespec="seconds"),
              "sites": {}, "items": []}
    if not isinstance(data["sites"], dict) or not data["sites"]:
        raise ValueError("缺少站点")
    for site, cards in data["sites"].items():
        if site not in SITES:
            raise ValueError("未知站点")
        if isinstance(cards, str) and cards in ("AUTH_REQUIRED", "SECURITY_BLOCK", "RATE_LIMITED", "UNAVAILABLE",
                                               "PAGE_NOT_READY", "ACCESS_DENIED","NO_VALID_CARDS"):
            report["sites"][site] = {"status": cards}
            continue
        if not isinstance(cards, list) or len(cards) > 30 or not all(isinstance(c, dict) for c in cards):
            raise ValueError(f"{site} 应是最多 30 条的列表或缺站状态")
        items = normalize(site, cards)
        if cards and not items:
            raise ValueError(f"{site} 没有能识别的原帖，请核对标题与原帖链接")
        aliases = {}
        for item in items:
            url = item.pop("_raw")
            match = next(c for c in cards if c.get("url") == url)
            comments = match.get("comments", [])
            if not isinstance(comments, list):
                raise ValueError("comments 需填写实际采样的评论列表，不能用总数")
            if comments:
                item["sample_comments"] = comments_for(comments, aliases, len(comments))
            if match.get("excerpt"):
                item["excerpt"] = sample_text(match["excerpt"])
        report["sites"][site] = {"status": "OK" if items else "EMPTY_RESULT", "method": "browser",
                                 "returned": len(cards), "unique": len(items),
                                 "excerpts": sum("excerpt" in i for i in items),
                                 "sample_comments": sum(len(i.get("sample_comments", [])) for i in items)}
        report["items"].extend(items)
    return report


def main():
    parser = argparse.ArgumentParser(description="离线整理浏览器读到的三站搜索结果")
    parser.add_argument("cards", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = convert(read_json(args.cards))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as dest:
        json.dump(report, dest, ensure_ascii=False, indent=2)
    print(json.dumps(report["sites"], ensure_ascii=False))
    return 0 if report["items"] else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        sys.exit(f"导入失败，{exc}")
