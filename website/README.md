# 微桥官网

中文、英文首页和下载页使用相同模板。`[[中文|English]]` 选择文案，`build.py` 中的 `RELEASES` 集中维护两个版本的标签、安装文档、字节数和 SHA-256。图片和视频只从已审核的资源清单复制。网站不读取微信消息、不收集安装数据，也不依赖远程脚本。

下载页的 ZIP 校验在浏览器内完成。首次读取前先核对字节数，匹配后用 Web Crypto 计算 SHA-256。更换候选版时，将 `RELEASES` 与对应附件 `release.json` 的 `bytes`、`sha256` 同步，并在两个语言版本分别测试正确包、选错版本和内容损坏的包。网页不请求上传文件。

## 本地检查

从仓库根目录运行。只需要 Python 3.12 的标准库。

```powershell
py -3.12 -B -m unittest test_website -v
$preview = Join-Path $env:TEMP ("weiqiao-site-" + [guid]::NewGuid().ToString("N"))
py -3.12 -B website/build.py $preview
py -3.12 -B -m http.server 8018 --bind 127.0.0.1 --directory $preview
```

打开 [本地首页](http://127.0.0.1:8018/)，分别检查 `/en/`、`/download/`、`/en/download/`。`#stable` 和 `#preview` 选择版本，`#desktop` 和 `#progress` 直接播放演示。测试换语言时是否保留版本、剪贴板不可用时能否手动复制、关闭脚本后是否还能下载。检查窄屏、深浅色和键盘焦点。

## 可选的浏览器回归

使用已安装 Playwright 和 Chromium 的测试环境，将稳定版和候选版原包分别放在 `dist/release-<版本标签>/Weiqiao-Windows-x64-portable.zip`。在仓库根目录运行 `py -3.12 -B -m website.verify_downloads`。通过 `--dist` 指定其他本地包目录。

脚本先比对原包与网站清单，再用临时目录生成网站，仅在回环地址服务。在中文版和英文版分别用 320px 与 1280px 窗口，检查正确包、版本不符、一键查看匹配版本、文件截断、同大小文件损坏、连续选取与浏览器缺少校验能力的提示。测试只改动临时副本，选文件后若页面发起网络请求，测试即失败。

## 公开附件检查

运行 `py -3.12 -B -m website.check_releases` 从公开地址匿名下载两个版本的 Windows ZIP 和清单。候选版还会核对发布清单、源代码提交、安装脚本和程序内的构建信息。该检查不会执行下载的程序或脚本。加 `--dist dist` 可以只核对已有的本地文件。

[Published downloads](../.github/workflows/published-downloads.yml) 在主分支更新网站版本清单或检查脚本时运行，也可在 GitHub Actions 手动触发。发布新版本时先准备好 Release 资产，再更新主分支和网站。Windows 离线回归仍然独立运行。

## 发布流程

1. 先确认对应的 GitHub Release 已公开。核对 Windows ZIP 的字节数和 SHA-256，安装脚本、说明和下载按钮必须指向同一版本。
2. 更新清单及中英文说明，运行测试，再用新的空目录构建。确认目录里只有生成的 HTML、CSS、脚本、站点地图、`.nojekyll` 和公开素材。
3. 仅将构建目录中的文件提交到 `gh-pages` 分支的根目录。GitHub Pages 从该分支根目录发布。主分支保存源码，两者各自提交。不要把项目目录、工作记录或本机账号数据作为发布目录。
4. 在[公开站点](https://sunpengsheng5-web.github.io/weixin-codex-bridge/)验证中英文页面、下载、校验值、视频和分享封面。对已公开的标签保持原始文件不变。

[Windows 操作实录](../design/weiqiao/share/workbench.mp4)录制了在独立窗口内搜索演示记录、进入详情和返回列表的操作。[微信进度示例](../design/weiqiao/share/wechat-progress.mp4)使用模拟消息和智能体，真实执行三组本地测试。两者均不含个人账号和真实私聊。渠道图标仅用于识别服务，来源与许可见[图标声明](../assets/channels/README.md)。
