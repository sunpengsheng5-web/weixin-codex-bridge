"""Build the unsigned Windows x64 onedir bundle and test the extracted archive."""
import hashlib
from importlib import metadata
from pathlib import Path
import json
import os
import platform
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
APP = BUILD / "portable-out" / "Weiqiao"
VERSION = runpy.run_path(str(ROOT / "app_version.py"))["VERSION"]
TAG = "v"+VERSION
DIST = ROOT / "dist" / ("release-"+TAG)
ARCHIVE = "Weiqiao-Windows-x64-portable.zip"
ASSETS = ["weiqiao.ico", *("channels/" + item for item in (
    "README.md", "LICENSE-Ant-Design.txt", "feishu.ico", "weixin.png", "telegram.png",
    "discord.png", "slack.png", "dingtalk.png"))]


def sha256(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def tree_hash(folder):
    files=[p for p in folder.rglob("*") if p.is_file()]
    files.sort(key=lambda p:p.relative_to(folder).as_posix().encode("utf-16-be"))
    manifest="".join(f"{sha256(f)}  {f.relative_to(folder).as_posix()}\n" for f in files)
    return hashlib.sha256(manifest.encode()).hexdigest()


def provenance():
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=ROOT,text=True,encoding="utf-8").strip()
    if git("status","--porcelain","--untracked-files=normal"):
        raise RuntimeError("Commit or remove pending source changes before producing a release")
    commit=git("rev-parse","--verify","HEAD")
    if not re.fullmatch("[a-f0-9]{40}",commit):
        raise RuntimeError("Missing build commit")
    return dict(version=VERSION,commit=commit,python=platform.python_version(),
                requirements=sha256(ROOT/"requirements-portable.txt"),
                repository="https://github.com/sunpengsheng5-web/weixin-codex-bridge")


def resource(info):
    parts=re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?",VERSION)
    if not parts:
        raise ValueError("Expected a release or numbered release candidate")
    numbers=tuple(int(p or 0) for p in parts.groups())
    fields=dict(FileDescription="微桥 · Weixin Codex Bridge",FileVersion=VERSION,
                ProductName="微桥",ProductVersion=VERSION,InternalName="Weiqiao",
                OriginalFilename="Weiqiao.exe",Comments=info["commit"])
    table=", ".join(f"StringStruct({k!r}, {v!r})" for k,v in fields.items())
    return (f"VSVersionInfo(ffi=FixedFileInfo(filevers={numbers},prodvers={numbers},"
            f"mask=0x3f,flags={2 if parts[4] else 0},OS=0x40004,fileType=1,subtype=0,date=(0,0)),"
            f"kids=[StringFileInfo([StringTable('080404B0',[{table}])]),"
            "VarFileInfo([VarStruct('Translation',[2052,1200])])])")


def freeze(info):
    if sys.version_info[:2] != (3, 12) or platform.machine().upper() != "AMD64":
        raise RuntimeError("Python 3.12 x64 required")
    if Path(sys.prefix).resolve() != BUILD / "portable-env":
        raise RuntimeError("Use build-portable.ps1")
    data = []
    stamp=BUILD/"build-info.json"
    stamp.write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
    version=BUILD/"windows-version.txt"
    version.write_text(resource(info),encoding="utf-8")
    data.extend(["--add-data",f"{stamp};.","--version-file",str(version)])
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


def portable_guide(info):
    # The release page carries the final ZIP hash. Embedding it in the ZIP
    # itself would invalidate that hash, or ship a previous release's values.
    repo=info["repository"]
    section="## 手机操作"
    _,found,usage=(ROOT / "docs/preview.md").read_text("utf-8").partition(section)
    if not found:
        raise ValueError("Missing mobile instructions")
    return f"""# 微桥 {TAG} · Windows x64 便携包

源码提交 [{info["commit"]}]({repo}/commit/{info["commit"]}) · [本版本文件和 SHA256SUMS.txt]({repo}/releases/tag/{TAG})

1. 在发布页核对 ZIP 摘要。本程序尚未做 Windows 发布者签名。
2. 如有旧版，请等任务和回传完成，从托盘退出。将整个 ZIP 解压到空目录，保留 _internal 文件夹。
3. 双击 Weiqiao.exe。在「帮助 → 关于」核对版本和提交。关闭窗口后仍在托盘运行。
4. 首次连接由本人扫码、确认权限。用绑定账号发「状态」核对目录。此操作不调用模型。
5. 要执行任务，需要在本机另行安装并登录相应的智能体。如收不到回复，请看「帮助 → 连接诊断」。

{section}{usage}"""


def licenses(info):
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
    (APP / "README.md").write_text(portable_guide(info),encoding="utf-8",newline="\n")
    shutil.copyfile(ROOT / "requirements-portable.txt", target / "requirements-portable.txt")


def verify(folder,info):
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
    if (proc.returncode or not result["ok"] or result.get("version")!=info["version"]
            or result.get("commit")!=info["commit"] or tree_hash(exe.parent)!=tree_hash(APP)):
        raise RuntimeError(result)
    print("Frozen offline checks passed:", result)


def pin_installer(template,manifest):
    """Generate a standalone installer; local files cannot substitute their own pins."""
    values=dict(version=manifest["tag"],revision=manifest["commit"],zipLength=manifest["bytes"],
                zipHash=manifest["sha256"],treeHash=manifest["treeSha256"])
    for key,value in values.items():
        template,n=re.subn(r"^\$"+key+r" = .+$","$"+key+" = "+repr(value),template,flags=re.M)
        if n!=1:
            raise RuntimeError("Installer pin missing: "+key)
    return template


def package(info):
    licenses(info)
    DIST.mkdir(parents=True,exist_ok=True)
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
        verify(folder,info)
        digest=sha256(zip_path)
        if provenance()!=info:
            raise RuntimeError("Source changed during build")
        source=f"weixin-codex-bridge-{TAG}.zip"
        subprocess.run(["git","archive","--format=zip","--prefix="+source[:-4]+"/",
                        "--output",str(DIST/source),info["commit"]],cwd=ROOT,check=True)
        manifest=dict(**info,tag=TAG,asset=ARCHIVE,bytes=zip_path.stat().st_size,
                      sha256=digest,treeSha256=tree_hash(APP),exeSha256=sha256(APP/"Weiqiao.exe"),
                      sourceSha256=sha256(DIST/source),source=source)
        (DIST/"release.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
        installer=pin_installer((ROOT/"install.ps1").read_text("utf-8-sig"),manifest)
        (DIST/"install-preview.ps1").write_text(installer,encoding="utf-8-sig",newline="\n")
        zip_path.replace(DIST / ARCHIVE)
        assets=(ARCHIVE,source,"release.json","install-preview.ps1")
        sums="".join(f"{sha256(DIST/name)}  {name}\n" for name in assets)
        (DIST/"SHA256SUMS.txt").write_text(sums,encoding="ascii",newline="\n")
        print(DIST / ARCHIVE, digest)


if __name__ == "__main__":
    info=provenance()
    freeze(info)
    package(info)
