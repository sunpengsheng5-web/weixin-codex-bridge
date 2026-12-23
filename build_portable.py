"""Build the unsigned Windows x64 onedir bundle and test the extracted archive."""
import hashlib
from importlib import metadata
from pathlib import Path
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
APP = BUILD / "portable-out" / "Weiqiao"
DIST = ROOT / "dist"
ARCHIVE = "Weiqiao-Windows-x64-portable.zip"
ASSETS = ["weiqiao.ico", *("channels/" + item for item in (
    "README.md", "LICENSE-Ant-Design.txt", "feishu.ico", "weixin.png", "telegram.png",
    "discord.png", "slack.png", "dingtalk.png"))]


def freeze():
    if sys.version_info[:2] != (3, 12) or platform.machine().upper() != "AMD64":
        raise RuntimeError("Python 3.12 x64 required")
    if Path(sys.prefix).resolve() != BUILD / "portable-env":
        raise RuntimeError("Use build-portable.ps1")
    data = []
    for name in ASSETS:
        file = ROOT / "assets" / name
        data.extend(["--add-data", f"{file};{file.parent.relative_to(ROOT)}"])
    subprocess.run([sys.executable, "-I", "-m", "PyInstaller", "--noconfirm", "--onedir",
                    "--windowed", "--noupx", "--name", APP.name,
                    "--icon", str(ROOT / "assets/weiqiao.ico"),
                    "--workpath", str(BUILD / "portable-work"), "--specpath", str(BUILD),
                    "--distpath", str(APP.parent), *data, "--hidden-import", "channels_cn",
                    "--hidden-import", "channels_intl", "--collect-submodules", "websockets",
                    "frozen_entry.py"], cwd=ROOT, check=True)


def licenses():
    target = APP / "licenses"
    target.mkdir()
    for name in ("LICENSE", "LICENSE-Tencent.txt"):
        shutil.copyfile(ROOT / name, target / name)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", target / "Python.txt")
    shutil.copyfile(Path(sys.base_prefix) / "tcl/tk8.6/license.terms", target / "Tk.txt")
    for line in (ROOT / "requirements-portable.txt").read_text("ascii").splitlines():
        name, version = line.split("==")
        dist = metadata.distribution(name)
        if dist.version != version:
            raise ValueError(name)
        files = [f for f in dist.files if ".dist-info/" in f.as_posix()
                 and f.name.lower().startswith(("license", "copying", "notice"))]
        if not files:
            raise ValueError(f"Missing license for {name}")
        for f in files:
            out = target / line.replace("==", "-") / Path(*f.parts[1:])
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f.locate(), out)
    shutil.copyfile(ROOT / "docs/portable.md", APP / "README.md")


def verify(folder):
    exe = folder / APP.name / "Weiqiao.exe"
    report = folder / "offline.json"
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "COMSPEC", "OS",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS"}}
    env.update(PATH=str(Path(env["SYSTEMROOT"]) / "System32"), LOCALAPPDATA=str(folder),
               APPDATA=str(folder), USERPROFILE=str(folder), HOME=str(folder), CODEX_HOME=str(folder))
    proc = subprocess.run([str(exe), "--self-test", str(report)], env=env, cwd=folder,
                          timeout=120, stdin=subprocess.DEVNULL)
    result = json.loads(report.read_text("utf-8"))
    if proc.returncode or not result["ok"]:
        raise RuntimeError(result)
    print("Frozen offline checks passed:", result)


def package():
    licenses()
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="便携 测试 ") as work:
        folder = Path(work)
        zip_path = folder / ARCHIVE
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(APP.rglob("*")):
                if not file.is_file():
                    continue
                if file.suffix.lower() in {".channels", ".jobs", ".sqlite", ".lnk", ".key",
                                          ".log", ".jsonl", ".pfx"} or file.name.lower() in {
                        "wechat.dat", "auth.json", "status.json", ".env"}:
                    raise RuntimeError(f"Unexpected item: {file}")
                archive.write(file, file.relative_to(APP.parent))
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(folder)
        verify(folder)
        with zip_path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        zip_path.replace(DIST / ARCHIVE)
        (DIST / (ARCHIVE + ".sha256")).write_text(f"{digest}  {ARCHIVE}\n", encoding="ascii")
        print(DIST / ARCHIVE, digest)


if __name__ == "__main__":
    freeze()
    package()
