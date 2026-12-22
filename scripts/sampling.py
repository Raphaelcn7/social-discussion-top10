"""Per-query local history. Persist digests, never raw text, profile names or cookies."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
import time
import unicodedata
from urllib.parse import urlsplit

PRESETS = {"light": (2, 8), "standard": (3, 12), "expanded": (4, 16)}
DAY = 86400


def add_options(parser):
    parser.add_argument("--sampling", choices=PRESETS, default="standard")
    parser.add_argument("--sample", type=int, choices=range(6))
    parser.add_argument("--comments", type=int, choices=range(17))
    parser.add_argument("--reserve-zhihu", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--previous-blank", action="store_true", help=argparse.SUPPRESS)


def resolve(args):
    size, limit = PRESETS[args.sampling]
    if args.sample is None:
        args.sample = size
    if args.comments is None:
        args.comments = limit
    return args


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def canonical(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def post_key(row):
    site = row["site"]
    path = urlsplit(row["url"]).path.rstrip("/")
    if site in ("xiaohongshu", "douyin"):
        path = path.split("/")[-1].lower()
    return digest(site + "|" + path)


def comment_key(row, text):
    return digest(post_key(row) + "|" + re.sub(r"\s+", "", canonical(text)))


def prefer_new(posts, recent):
    return [p for p in posts if post_key(p) not in recent and
            (p["site"] != "zhihu" or question_key(p) not in recent)]


def question_key(row):
    return digest("thread|" + row["url"].split("/answer/")[0])


class History:
    def __init__(self, keyword, folder=None):
        self.keyword = canonical(keyword)
        self.path = folder / (digest(self.keyword)+".json") if folder else None
        self.comments, self.posts = {}, {}
        self.now = int(time.time())
        if self.path and self.path.exists():
            data = json.loads(self.path.read_text("utf-8"))
            for key, target in (("comments", self.comments), ("posts", self.posts)):
                for value, stamp in data[key].items():
                    if re.fullmatch("[a-f0-9]{64}", value) and 0 <= self.now-stamp < 30*DAY:
                        target[value] = stamp

    def add(self, row, text, stamp):
        if not text or not 0 <= self.now-stamp < 30*DAY:
            return
        for target, key in ((self.posts, post_key(row)), (self.comments, comment_key(row, text))):
            target[key] = max(stamp, target.get(key, 0))

    def seed(self, data):
        """Read a previous candidates file or prepared evidence (including its supplements)."""
        from datetime import datetime
        from collect import sample_text
        report = data.get("report", data)
        if canonical(report["keyword"]) != self.keyword:
            raise ValueError("历史样本须与本轮关键词相同")
        when = datetime.fromisoformat(report["time"])
        if not when.tzinfo:
            raise ValueError("历史时间缺少时区")
        stamp = int(when.timestamp())
        if stamp > self.now:
            raise ValueError("历史样本时间晚于当前时间")
        self.remember_checks(report, stamp)
        if "report" in data:
            for comment in data["comments"]:
                self.add(data["posts"][comment["parent"]], sample_text(comment["text"]), stamp)
        else:
            for row in report["items"]:
                for c in row.get("sample_comments", []):
                    self.add(row, sample_text(c if isinstance(c, str) else c["text"]), stamp)

    def recent(self):
        return {key for key, stamp in self.posts.items() if self.now-stamp < DAY}

    def remember_checks(self, report, stamp):
        """Avoid re-opening recently checked empty threads, even on pre-status exports."""
        if not 0 <= self.now-stamp < DAY:
            return
        for row in report["items"]:
            if row["site"] not in ("douyin","zhihu"):
                continue
            errors = report["sites"][row["site"]].get("detail_errors", [])
            if any(f"{row['id']} comments {code}" in errors
                   for code in ("NOT_VISIBLE","EMPTY_RESULT","COMMENTS_CLOSED")):
                key = post_key(row)
                self.posts[key] = max(stamp, self.posts.get(key, 0))

    def annotate(self, report):
        self.remember_checks(report, self.now)
        seen = set(self.comments)
        for site, info in report["sites"].items():
            if info["status"] != "OK":
                continue
            current = set()
            for row in report["items"]:
                if row["site"] != site:
                    continue
                for c in row.get("sample_comments", []):
                    key = comment_key(row, c["text"])
                    c["seen_before"] = key in seen
                    current.add(key)
                    self.add(row, c["text"], self.now)
            info["new_texts"] = len(current - seen)
            info["repeat_texts"] = len(current & seen)

    def save(self):
        if not self.path or not self.posts:
            return
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=self.path.parent, delete=False, encoding="utf-8") as out:
            json.dump(dict(comments=self.comments, posts=self.posts), out)
        os.replace(out.name, self.path)
