"""Build a self-contained, bilingual GitHub Pages tree with Python 3.12."""
from dataclasses import dataclass
from html import escape
from pathlib import Path
import argparse
import json
import re
import shutil
from string import Template

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROD = "https://sunpengsheng5-web.github.io/weixin-codex-bridge/"
REPO = "https://github.com/sunpengsheng5-web/weixin-codex-bridge"
CHANNELS = ("weixin.png", "dingtalk.png", "feishu.ico", "telegram.png", "discord.png", "slack.png")
BRAND = "design/weiqiao/"
PUBLIC_ASSETS = (
    BRAND + "brand/weiqiao.svg", BRAND + "desktop.png", BRAND + "desktop-light.png",
    BRAND + "sessions.png", BRAND + "history.png", BRAND + "share/social.png", BRAND + "share/wechat-progress.mp4",
    BRAND + "share/workbench.mp4",
    "assets/channels/LICENSE-Ant-Design.txt", *("assets/channels/" + f for f in CHANNELS),
)


@dataclass(frozen=True)
class Release:
    tag: str
    doc: str
    size: int
    sha: str

    @property
    def package(self):
        return f"{REPO}/releases/download/{self.tag}/Weiqiao-Windows-x64-portable.zip"

    def prompt(self, en):
        doc = f"{REPO}/blob/main/{self.doc}"
        if en:
            return f"Follow {doc} to verify, install and launch Weiqiao {self.tag} on this Windows PC."
        if self.doc == "INSTALL.md":
            return f"请按 {doc} 帮我安装并启动微桥。"
        return f"请按 {doc} 帮我校验、安装并启动微桥 {self.tag} 候选版。"


RELEASES = {
    "stable": Release("v0.3.0", "INSTALL.md", 40643792,
                      "e2c921a086390792fc160ccc2410ec47d7d6e309322b3cc49df0357723b8b8dc"),
    "preview": Release("v0.4.0-rc.3", "docs/preview.md", 40800447,
                       "c98c403452c4180ec61c45befa8ed71399987b1f1db55fea45cf7a59bf183ed8"),
}


def tr(text, en):
    """Select the Chinese or English text at each [[Chinese|English]] marker."""
    result = re.sub(r"\[\[([^|\]]+)\|([^\]]+)\]\]", lambda m: m[2 if en else 1], text)
    if "[[" in result or "]]" in result:
        raise ValueError("Unresolved language marker")
    return result


def template(name, en, **fields):
    src = (HERE / (name + ".html")).read_text("utf-8")
    page = Template(tr(src, en)).substitute(fields)
    if re.search(r"@\w+@|\$\{\w+\}", page):
        raise ValueError(f"Unresolved template field in {name}")
    return page


def render(page, en):
    dl = page == "download"
    sub = "download/" if dl else ""
    prefix = "en/" if en else ""
    path = prefix + sub
    base = "../" * path.count("/") or "./"
    title = tr("[[下载微桥 · Windows x64|Download Weiqiao for Windows x64]]" if dl else
               "[[微桥 · 在微信里接着用电脑上的 Codex|Weiqiao · Use your Windows Codex sessions from WeChat]]", en)
    description = tr(
        "[[下载微桥稳定版或候选版，复制一句话安装指令，核对 Windows 便携包的 SHA-256。|Choose the stable or preview Windows build, copy an agent install request and verify your ZIP.]]" if dl else
        "[[微信里选择本机 Codex 会话、查看进度、收取文件。微桥是开源的 Windows 托盘程序，可接入钉钉、飞书、Telegram、Discord 和 Slack。|Continue a local Codex session, check progress and get files in WeChat. An open-source Windows tray app with optional DingTalk, Feishu, Telegram, Discord and Slack support.]]", en)
    fields = dict(base=base, home=base + prefix, download=base + prefix + "download/",
                  other=base + ("" if en else "en/") + sub, repo=REPO,
                  guide=f"{REPO}/blob/main/" + ("README.en.md" if en else "README.md"),
                  security=f"{REPO}/blob/main/" + ("README.en.md#security-and-privacy" if en else "SECURITY.md"),
                  lang="en" if en else "zh-CN", locale="en_US" if en else "zh_CN",
                  title=escape(title), description=escape(description),
                  published=PROD + path, chinese=PROD + sub, english=PROD + "en/" + sub,
                  og=PROD + "assets/social.png", active='aria-current="page"' if dl else "")
    for kind, release in RELEASES.items():
        fields[kind] = release.tag
        fields[kind + "_prompt"] = escape(release.prompt(en))
        fields[kind + "_doc"] = f"{REPO}/blob/main/{release.doc}"
    if dl:
        choices = []
        for kind, release in RELEASES.items():
            choices.append(template(
                "package", en, **fields, key=kind, version=release.tag, sha=release.sha,
                size=f"{release.size / 1048576:.1f} MiB", bytes=release.size, file=release.package,
                prompt=fields[kind + "_prompt"], docs=fields[kind + "_doc"],
                sums=f"{REPO}/releases/download/{release.tag}/SHA256SUMS.txt",
                label=tr("[[稳定版|Stable]]" if kind == "stable" else "[[候选版|Preview]]", en),
                feature=tr("[[日常使用。原版工作台，钉钉与飞书手动配置。|For everyday use. Original interface with manual DingTalk and Feishu setup.]]" if kind == "stable" else
                           "[[选会话并交办任务，查看微信收发时间。支持钉钉、飞书扫码接入。|Choose a session and send a task in one reply. Check message times or pair DingTalk and Feishu by QR.]]", en)))
        fields["packages"] = "\n".join(choices)
    else:
        schema = dict(name="Weiqiao", alternateName="微桥", url=PROD + path,
                      operatingSystem="Windows x64", applicationCategory="DeveloperApplication",
                      license=REPO + "/blob/main/LICENSE", description=description, codeRepository=REPO)
        schema.update({"@context": "https://schema.org", "@type": ["SoftwareApplication", "SoftwareSourceCode"]})
        fields["schema"] = json.dumps(schema, ensure_ascii=False)
    body = template(page, en, **fields)
    return path, template("layout", en, **fields, body=body)


def build(target):
    # Only emit files we enumerate. Never copy a checkout or runtime directory.
    if target.exists() and any(target.iterdir()):
        raise ValueError("Use an empty output folder")
    target.mkdir(exist_ok=True, parents=True)
    assets = target / "assets"
    assets.mkdir()
    for entry in PUBLIC_ASSETS:
        src = ROOT / entry
        if src.is_symlink() or not src.resolve().is_relative_to(ROOT):
            raise ValueError(entry)
        shutil.copyfile(src, assets / src.name)
    for name in ("site.css", "site.js"):
        (assets / name).write_text((HERE / name).read_text("utf-8"), "utf-8", newline="\n")
    links = []
    for page in ("home", "download"):
        for en in (False, True):
            path, markup = render(page, en)
            directory = target / path
            directory.mkdir(exist_ok=True, parents=True)
            (directory / "index.html").write_text(markup, "utf-8", newline="\n")
            links.append(f"<url><loc>{PROD}{path}</loc></url>")
    (target / "404.html").write_text(template("404", False, site=PROD, repo=REPO), "utf-8", newline="\n")
    (target / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(links) + "\n</urlset>\n", "utf-8", newline="\n")
    (target / ".nojekyll").touch()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
