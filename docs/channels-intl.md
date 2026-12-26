# Telegram、Discord、Slack 私信

便携版已含渠道组件。从源码手动安装时，在项目根目录用 PowerShell 执行 `.\.venv\Scripts\python.exe -m pip install -r requirements-intl.txt`。只需主动连出 HTTPS 或 WSS，无需开放入站端口。为每个平台单独创建机器人。仅在本机配置中填写令牌，避免发到聊天或保存进仓库。配置的成员可操作本机项目，请核对本人 ID。

候选版手动配置后，选择共用会话或仅查看状态。用填写的本人 ID 在 5 分钟内私聊机器人，发送本机显示的 6 位配对码。输错 5 次或超时后需重新配对。切勿把配对码发送到群聊。旧账号会保留到新账号通过验证。

## Telegram

1. 在官方 [BotFather](https://t.me/BotFather) 用 /newbot 新建机器人，将令牌填入 token。本人向机器人私发 /start。
2. owner_id 填本人十进制用户 ID。如果需要查询，可在启动桥之前通过本地受信任程序调用 [getUpdates](https://core.telegram.org/bots/api#getupdates)，核实自己刚发的消息与 message.from.id。不要把带 token 的地址贴到浏览器或聊天。
3. 该机器人必须没有 webhook，且只能由一个进程长轮询。程序不会删除现有 webhook。发送使用 [sendMessage](https://core.telegram.org/bots/api#sendmessage)。

## Discord

1. 在 [Developer Portal](https://discord.com/developers/applications) 新建应用，用 Bot 页的机器人令牌填写 token。只使用 bot 安装范围，将机器人添加到本人的私人服务器，无需管理员权限。
2. 在 Discord 高级设置中打开开发者模式，右击本人头像复制用户 ID，填入 owner_id。允许该服务器成员私信，并先私信机器人。
3. 只订阅 [DIRECT_MESSAGES](https://docs.discord.com/developers/events/gateway#gateway-intents)，无需特权消息内容权限。核对 [Create DM](https://docs.discord.com/developers/resources/user#create-dm) 返回的单人会话后接收和回复。断线重新登录，离线期间的消息可能丢失。

## Slack

1. 在 [Slack Apps](https://api.slack.com/apps) 新建单工作区应用。Basic Information 中生成具备 connections:write 的应用级令牌 xapp-，填入 app_token。启用 [Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode/)。
2. OAuth & Permissions 添加机器人权限 im:history、[im:write](https://docs.slack.dev/reference/methods/conversations.open/)、[chat:write](https://docs.slack.dev/reference/methods/chat.postMessage/)。在 Event Subscriptions 启用事件并订阅机器人事件 [message.im](https://docs.slack.dev/reference/events/message.im/)。App Home 启用 Messages Tab 并允许用户发消息。
3. 安装或重新安装到目标工作区，把同一应用的 xoxb- 机器人令牌填入 token。个人资料的更多菜单中复制本人成员 ID，填入 owner_id。

## 验收

校准电脑时钟，等显示在线后再发一条纯文字。程序忽略启动前消息、其他用户、群聊、编辑与附件。Telegram 时间戳只有秒级，启动当秒的消息可能被过滤。长回复分段发送，若平台限流，可能只送达部分内容。私信回复只发给配置的本人。状态在线仅说明已建立接收连接，请用本人私信检查双向收发。

离线验证可运行 `.\.venv\Scripts\python.exe -B -m unittest test_channels_intl`。测试模拟了各平台接口，不需要真实凭据。
