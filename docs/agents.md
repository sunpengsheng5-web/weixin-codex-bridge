# 用 Claude 或 DeepSeek 处理本机项目

这两个入口都调用 Windows 版 Claude Code。桥会验证 claude.exe 的 Anthropic 发布者签名，支持用户目录 .local/bin 和默认 npm 全局安装路径。本机检查使用 Claude Code 2.1.159。可执行 `claude --version` 和 `claude --help` 核对版本与参数。

## 启用

- Claude 使用本机 Claude Code 登录。在本机终端执行 `claude` 完成官方登录，按对应账号权益或付费方案使用。桥不读取外部 ANTHROPIC_BASE_URL 或 ANTHROPIC_API_KEY 环境变量。
- DeepSeek 在 [DeepSeek 开放平台](https://platform.deepseek.com/) 创建 API Key 并检查余额。只在桥的本机设置中填写，消息、项目文件和命令行中均不要放入密钥。此入口使用 deepseek-flash，API 费用由 DeepSeek 账户承担。
- 第一次使用时先选可信的测试目录，发送「只列出当前目录的文件名」，接着发送「在当前目录创建 hello.txt，内容为 hello」。在本机检查文件，再发送「把刚才的内容换成 world」验证续接。仅在确认可向所选服务提供项目内容后使用。

## 隔离与权限

一个服务下可以延续同一会话。Claude、DeepSeek 和 Codex 各自保存会话，不能互相续接。启动时只传入所选会话的 UUID，不自动继续最近的个人会话。DeepSeek 的 Claude Code 配置和会话目录为 %LOCALAPPDATA%\WeixinCodexBridge\deepseek-cli。它使用独立的进程环境，不更改用户的 Claude 设置。

[DeepSeek 官方接入指南](https://api-docs.deepseek.com/quick_start/agent_integrations/claude_code/)提供了 Claude Code 的兼容端点。此处启用本机 [Claude Code 的 --bare 模式](https://code.claude.com/docs/en/cli-reference)，跳过 OAuth 与钥匙串，按 [Anthropic 兼容 API](https://api-docs.deepseek.com/guides/anthropic_api) 使用 ANTHROPIC_API_KEY 传入 DeepSeek 密钥，地址固定为 https://api.deepseek.com/anthropic 。

两种入口均仅接收文字，禁止附图。任务经标准输入传递，只启用 Read、Glob、Grep、Edit 和 Write，使用 [acceptEdits 权限模式](https://code.claude.com/docs/en/permissions) 自动允许工作目录下的普通文件编辑。禁用命令执行工具、用户自定义钩子、斜杠技能和外部 MCP 配置。无法运行编译、安装依赖或执行测试。工具权限不提供操作系统级隔离。请勿选择包含密钥、敏感资料或不可信项目指令的工作区。

单轮上限 30 分钟。取消会终止进程树，已经写入的文件不会自动回滚。失败时请先核对签名、登录或余额、目录权限及会话是否存在。

离线测试命令为 `.\.venv\Scripts\python.exe -B -m unittest test_other_agents`。测试替换了 CLI 子进程，未向模型发送请求，真实登录、计费、会话恢复与文件编辑需在启用后验证。
