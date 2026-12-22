"""Install portable skill files and prepare an optional private browser runtime."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

NAME = "social-discussion-top10"
ROOT = Path(__file__).resolve().parents[1]
FILES = ("SKILL.md", "references/browser.md", "references/connection.md", "references/accounts.md",
         "scripts/collect.py", "scripts/rank.py", "scripts/import_cards.py",
         "scripts/accounts.py", "scripts/search.py",
         "scripts/dual.py", "scripts/visible.py", "scripts/sampling.py", "scripts/compare.py", "references/analysis.md",
         "scripts/setup_skill.py", "scripts/local_browser.py", "scripts/setup.ps1", "scripts/setup.sh")
AGENTS = {"codex": ".agents/skills", "claude-code": ".claude/skills",
          "workbuddy": ".workbuddy/skills"}
PW_VERSION = "1.62.0"


def state_dir():
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path.home() / ".local/share"
    return base / NAME


def env_dir():
    return state_dir() / f"py{sys.version_info.major}{sys.version_info.minor}-pw{PW_VERSION}"


def interpreter():
    return env_dir() / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install_files(target):
    """Stage only distributable files. Never replace a different installation."""
    for name in FILES:
        if not (ROOT / name).is_file() or (ROOT / name).is_symlink():
            raise RuntimeError(f"安装包文件缺失或异常 {name}")
    if target.is_symlink():
        raise RuntimeError("目标是符号链接，保留原安装")
    if target.exists():
        for name in FILES:
            dest = target / name
            if not dest.is_file() or dest.is_symlink() or dest.read_text("utf-8") != (ROOT / name).read_text("utf-8"):
                raise RuntimeError("已有不同版本，保留原文件。请先确认如何处理旧版。")
        return "unchanged"
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".top10-") as tmp:
        stage = Path(tmp) / NAME
        for name in FILES:
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        stage.rename(target)
    return "installed"


def connected_profile():
    try:
        from collect import opencli_command
        cli = opencli_command()
        out = subprocess.run(cli + ["profile", "list"], capture_output=True, timeout=15,
                             encoding="utf-8", errors="replace")
        profiles = re.findall(r"(?m)^\s*(\S+)\s+[—-]\s+connected\b", out.stdout)
        selected = os.environ.get("OPENCLI_PROFILE")
        if out.returncode == 0:
            if selected:
                return selected if selected in profiles else None
            if len(profiles) == 1:
                return profiles[0]
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        pass
    return None


def run(command, timeout=240):
    result = subprocess.run([str(x) for x in command], timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"环境配置未通过（退出码 {result.returncode}），请查看上面的安装或浏览器提示")


def prepare_browser(script):
    state_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    env = env_dir()
    if env.is_symlink():
        raise RuntimeError("运行目录为符号链接，未修改")
    python = interpreter()
    if not python.exists():
        if shutil.which("uv"):
            run(["uv", "venv", "--python", sys.executable, env])
        else:
            run([sys.executable, "-m", "venv", env])
    test = subprocess.run([python, "-I", "-c",
                           "from importlib.metadata import version; import playwright.sync_api; "
                           f"assert version('playwright') == '{PW_VERSION}'"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    if test.returncode:
        pkg = f"playwright=={PW_VERSION}"
        if shutil.which("uv"):
            run(["uv", "pip", "install", "--python", python, "--only-binary", ":all:", pkg])
        else:
            run([python, "-I", "-m", "pip", "install", "--disable-pip-version-check",
                 "--only-binary=:all:", pkg])
    check = [python, "-B", "-X", "utf8", script, "check"]
    probe = subprocess.run(check, timeout=75)
    if probe.returncode == 3:
        # No supported system browser. Download Chromium into this skill's data directory.
        env_vars = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(state_dir() / "browsers"))
        subprocess.run([python, "-I", "-m", "playwright", "install", "chromium"],
                       env=env_vars, timeout=600, check=True)
        run(check, timeout=75)
    elif probe.returncode:
        raise RuntimeError("浏览器自检失败，不能确认本机可用")


def choose_target(args):
    if args.in_place:
        return ROOT
    if args.skills_dir:
        return args.skills_dir.expanduser().absolute() / NAME
    if args.agent == "codex":
        legacy = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills" / NAME
        if legacy.exists():
            return legacy
    return Path.home() / AGENTS[args.agent] / NAME


def main():
    parser = argparse.ArgumentParser(description="安装三平台热议榜并检查本机环境")
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument("--agent", choices=AGENTS)
    dest.add_argument("--skills-dir", type=Path, help="当前客户端确认的技能父目录")
    dest.add_argument("--in-place", action="store_true", help="当前目录已由客户端导入")
    parser.add_argument("--mode", choices=("auto", "agent", "browser", "opencli", "status"), default="auto")
    parser.add_argument("--login", action="store_true", help="环境就绪后打开专用浏览器，等待本人登录")
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        parser.error("需要 Python 3.10+")
    target = choose_target(args)
    if args.mode == "status":
        print(json.dumps({"python": sys.executable, "files_present": all((target / f).is_file() for f in FILES),
                          "browser_configured": interpreter().is_file() and (state_dir()/"channel").is_file(),
                          "site_access": "not_tested"}, ensure_ascii=False))
        return 0
    files = install_files(target)
    print(json.dumps({"files": files, "skill": str(target)}, ensure_ascii=False), flush=True)
    for helper in ("import_cards", "rank", "accounts", "search", "dual", "compare"):
        subprocess.run([sys.executable, "-B", "-X", "utf8", target / f"scripts/{helper}.py", "--help"],
                       stdout=subprocess.DEVNULL, check=True, timeout=20)
    from accounts import initialize, summary, config_path, load
    mode = args.mode
    account = None
    if mode=="auto" and config_path().is_file() and not args.login:
        data = load()
        print(json.dumps({"mode":"existing", "python":sys.executable, "scripts_ok":True,
                          **summary(data)}, ensure_ascii=False))
        return 0
    if mode in ("auto","opencli") and not args.login:
        account = connected_profile()
    if mode == "auto":
        mode = "browser" if args.login or (state_dir()/"profile").exists() else (
            "opencli" if account else "browser")
    if args.login and mode != "browser":
        parser.error("--login 仅适用于专用浏览器")
    local = target / "scripts/local_browser.py"
    if mode == "browser":
        prepare_browser(local)
    elif mode == "opencli" and not account:
        raise RuntimeError("OpenCLI 未连接到唯一或指定的浏览器，检查 opencli profile list")
    data = initialize(mode, account if mode=="opencli" else None)
    print(json.dumps({"mode": mode, "python": sys.executable, "scripts_ok": True,
                      **summary(data)}, ensure_ascii=False), flush=True)
    if args.login:
        active = set(data["active"].values())
        if len(active)!=1 or data["accounts"][next(iter(active))]["kind"]!="browser":
            raise RuntimeError("已有其他账号选择，已保留，请用 accounts.py login 指定登录别名")
        return subprocess.call([interpreter(), "-B", "-X", "utf8", local, "login",
                                "--account", next(iter(active))])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, subprocess.SubprocessError, OSError, ValueError, KeyError) as exc:
        sys.exit(f"配置未完成，{exc}")
