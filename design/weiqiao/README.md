# 微桥 Windows 工作台

[工作台预览](desktop.png) 来自原生窗口，项目、任务和时间为演示数据。实际程序从任务服务读取状态。

## 使用顺序

1. 从顶栏接入本人通讯账号。单击已接入的平台切换账号。主账号使用微信，其他渠道按主账号分别保存。
2. 在项目行核对路径。点击项目名右侧的智能体选择器切换服务，点击路径打开目录。切换项目和新会话只在任务空闲时启用。
3. 在日志、任务队列、会话和定时任务四个页签之间切换。主界面不显示引导长文。日志只保留最近 800 条运行事件，当前队列页显示本机任务摘要。
4. Ctrl+O 选择目录，Ctrl+N 新建会话，Ctrl+F 搜索，Ctrl+L 清空当前日志，F5 刷新，F1 查看使用说明。

## 标志和样式

双拱轮廓衔接左右两端，左侧带短对话尾，右侧薄荷绿圆点表示连接。品牌色只用于标志和主操作。工作区用深灰色，绿色表示已连接，橙色表示需处理，红色标记异常。平台图标仅用于识别对应服务。

- [矢量原稿](brand/weiqiao.svg) 与 [1024 像素版本](brand/weiqiao.png)
- [小尺寸图标](brand/tray.svg) 与 [Windows 多尺寸 ICO](../../assets/weiqiao.ico)
- [六个平台图标来源](../../assets/channels/README.md)
- [导出脚本](export_assets.py) 通过本机 Chromium 和 Playwright 渲染 SVG，生成 16 至 256 像素的 Windows 图标，桌面运行不依赖浏览器。
- 初版连接插图保留在设计目录，工作台不显示。标志概念由图像生成工具起草，实际使用的 SVG 为独立绘制，图标尺寸由脚本导出。

<details>
<summary>标志概念提示词</summary>

Use case: logo-brand. Design ONE finished original icon for a refined Windows developer desktop app called Weiqiao, connecting personal chat to a local coding agent. Square 1:1 transparent PNG, the ONLY object an almost full-canvas rounded square app tile seen perfectly front-on, silhouette with soft continuous corners, width about 91 percent of canvas. Sumptuous saturated ultramarine blue transitioning gently to rich iris violet, quiet lighter glow from upper left, very thin luminous inner rim, substantial clean geometry, restrained soft depth like premium enamel. On this tile center a single very bold geometric white symbol: two broad, smooth, side-by-side arched bridge spans drawn as one continuous white lowercase m-like arch / folded white ribbon with a short angled speech-bubble tail descending on the left, a small contrasting luminous mint round node under the right arch. Make a simple iconic silhouette and beautifully balanced negative space, great optical legibility at 24 pixels. White emblem fills 70 percent of tile width. Clean, playful, striking, understated. No type, no numbers, no wordmark, no small detail, no existing WeChat or OpenAI shapes, no browser, no photographed material or grain, no shadows spilling outside of the tile, no background, no drop shadow, no visual identity board, no extra variants. Exactly one centered finished icon.
</details>
