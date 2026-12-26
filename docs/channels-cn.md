# 钉钉与飞书私聊接入

先在微桥接入微信主账号。每个渠道只允许一个账号操作本机项目和会话。请限制机器人的可见范围，只绑定自己使用的账号。

## 扫码接入（候选版）

1. 点顶部的钉钉或飞书图标，用相应手机应用扫码，按平台提示授权机器人。已接入时先选「切换账号」。
2. 飞书通常会返回扫码人的身份。钉钉或飞书未返回身份时，电脑会显示 6 位配对码，3 分钟内把它单独发到刚授权的机器人私聊中。
3. 在电脑上确认是本人扫码，点「选择权限」。仅在允许该账号读写项目、控制队列和使用同一会话时选「是」，选「否」仅查看状态。接入成功后，在对应机器人私聊中发送「状态」检查收发，不调用模型。

扫码用于接入机器人。组织策略可能要求管理员审批。关闭弹窗会停止本机等待，已在平台创建的机器人仍需到平台管理。切勿转发二维码和配对码。二维码及配对码只在内存中处理，验证连接成功后才加密保存账号配置。

公开的 v0.3.0 便携版使用手动配置。已有机器人也可以在新版扫码窗口点「手动配置」，仅在本机填写密钥。手动配置后，用指定账号在 5 分钟内将本机配对码发送到机器人私聊。配对码会在 5 次错误后失效。微桥使用出站 HTTPS 和 WSS，无需开放公网入站端口。

便携版已含渠道组件。从源码手动安装时，在项目目录执行以下命令。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-cn.txt
```

## 手动配置钉钉

1. 在[钉钉开放平台](https://open-dev.dingtalk.com/)创建企业内部应用，添加机器人能力，启用人与机器人单聊，消息接收选 Stream 模式。可参考[官方 Stream 机器人教程](https://opensource.dingtalk.com/developerpedia/docs/explore/tutorials/stream/bot/python/intro/)。
2. 申请“企业内机器人发送消息权限”，确认允许主动发单聊。若企业要求出口 IP 白名单，按管理员要求登记本机网络出口。发布应用并将本人加入使用范围。参见[单聊发送接口](https://dingtalk.apifox.cn/api-140273128)。
3. 填写应用的 Client ID（AppKey）和 Client Secret（AppSecret）。此适配器使用 Client ID 作为 robotCode。请管理员从该企业通讯录核实本人的 UserID，填入 Staff ID。它对应消息里的 senderStaffId，不能用手机号、钉钉号或 unionId。
4. 保存并启动入口，在钉钉搜索该机器人，打开单聊测试。

## 手动配置飞书

1. 在[飞书开发者后台](https://open.feishu.cn/app)创建企业自建应用，添加机器人。申请获取用户发给机器人的单聊消息 `im:message.p2p_msg:readonly` 和以应用身份发消息 `im:message:send_as_bot`。参见[官方机器人指南](https://open.feishu.cn/document/uAjLw4CM/ukzMukzMukzM/feishu-cards/quick-start)和[发送消息接口](https://open.feishu.cn/document/server-docs/im-v1/message/create)。
2. 填入 App ID、App Secret 和本人在**这个应用**下的 open_id（通常以 ou_ 开头）。可在飞书 API 调试台选择此应用，使用人员选择器获取本人的 open_id。不同应用的 open_id 不通用。
3. 先启动本机入口，保持在线。在开发者后台的“事件与回调”中选择使用长连接接收事件，保存并订阅接收消息 `im.message.receive_v1`。参见[官方事件接收说明](https://open.feishu.cn/document/server-docs/event-subscription-guide/event-subscription-configure-/encrypt-key-encryption-configuration-case)。
4. 创建并发布版本，确认审批通过、本人在可用范围内，然后打开机器人单聊测试。

## 验证和排查

确认电脑时间准确，使用本人单聊发送“只回复 123”，确认回复回到原单聊。在线仅表示已建立连接。无回复时核对事件订阅、本人 ID、应用发布状态和发送权限。同一应用避免同时运行多个接收实例，以免事件分给其他实例。

仅处理入口启动后、最近两分钟内的纯文本，去重依据为消息 ID。群聊、附件、其他身份和明显超前的时间戳会被忽略。断开后约十秒再连接。发送失败不会改投其他人。

离线验证命令为 `.\.venv\Scripts\python.exe -m unittest -v test_channels_cn`。测试使用模拟网络和官方 SDK 解析消息，无法验证企业授权或真实送达。飞书连接使用固定版本 SDK 的内部帧处理和心跳接口，升级依赖前应复测。
