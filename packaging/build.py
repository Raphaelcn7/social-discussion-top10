"""Build the two installable ZIPs from a fixed list of portable resources."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
NAME = "social-discussion-top10"
FILES = (
    "SKILL.md", "references/connection.md", "references/browser.md",
    "scripts/collect.py", "scripts/import_cards.py", "scripts/rank.py",
    "scripts/setup_skill.py", "scripts/local_browser.py", "scripts/setup.ps1", "scripts/setup.sh",
    "scripts/accounts.py", "scripts/search.py", "references/accounts.md",
    "scripts/dual.py", "scripts/visible.py", "scripts/sampling.py", "scripts/compare.py", "references/analysis.md",
)
WB = """display_name: 三平台热议榜
display_name_en: Social Discussion Top 10
description_zh: 汇总三站内容与真实提问，分别列出热度、需求前十和选题机会。
description_en: Rank topic popularity and audience questions, then identify editorial opportunities with sources.
version: "1.4.0"
author: Raphaelcn7
examples_zh:
  - 用三平台热议榜查降噪耳机，给我前十和原帖。
examples_en:
  - Find the top ten discussions about noise cancelling headphones on Xiaohongshu, Douyin and Zhihu.
"""


def build(folder):
    folder.mkdir(exist_ok=True, parents=True)
    sums = []
    for suffix in ("", "-workbuddy"):
        archive = folder / f"{NAME}{suffix}.zip"
        with ZipFile(archive, "w") as dest:
            for rel in FILES:
                text = (ROOT / rel).read_text(encoding="utf-8")
                if rel == "SKILL.md" and suffix:
                    head, body = text.split("\n---\n", 1)
                    text = head + "\n" + WB + "---\n" + body
                item = ZipInfo(f"{NAME}/{rel}")
                item.external_attr = 0o100644 << 16
                dest.writestr(item, text.encode("utf-8"), compress_type=ZIP_DEFLATED)
        sums.append(f"{sha256(archive.read_bytes()).hexdigest()}  {archive.name}")
    (folder / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")
    print("\n".join(sums))


if __name__ == "__main__":
    build(ROOT / "dist")
