# RecallPin · 使用与排错

## 可选的备用面板

默认安装只注册本地插件。需要固定的 Codex 内置浏览器标签时，可另行启用 Windows 当前用户的备用面板。已配置的标签直接点击即可使用。

- Enable-Panel.cmd 启用当前 Windows 用户的 RecallPin 自启动快捷方式，在受限的数据目录保存一份轻量运行文件，显示本机固定地址。第一次在 Codex 内置浏览器打开这个地址即可。再次登录 Windows 时自动启动，无需每次运行命令。若误关标签可从内置浏览器历史重新打开。
- Disable-Panel.cmd 仅停用备用面板，移除其快捷方式、运行文件和连接设置，保留官方插件和搜索索引。主安装目录中的 Uninstall.cmd 会一并停用此功能。
- 备用进程占用本机一个固定回环端口，客户端退出时也会保留端口。不接受其他程序或不同 Windows 用户的请求。每次页面与搜索请求都核对 TCP 连接、当前用户、Windows 应用包和已安装程序路径。登录凭证不会写入地址。搜索时再次检查当前 Codex 账号。该功能限于经过验证的 Windows 商店版软件包。
- 只想临时试用时，Open-Panel.cmd 可另行启动一个临时服务，采用带随机片段的本地私有链接。它不使用常用面板的进程身份校验，15 分钟没有有效请求就会退出。不要把临时链接发进聊天。

## 搜索规则

| 输入示例 | 能匹配的内容 |
| --- | --- |
| 茶叶 | 连续两个字。不会把分散的“茶”和“叶”当成命中 |
| 茶叶网页 | 完整词组，或同一对话不同消息中的“茶叶”和“网页” |
| 商品 Oolong | 中文与英文同时匹配，忽略英文大小写 |
| roastnig | 对至少五个字母的英文词尝试一次增删、替换或相邻交换 |
| 2026年12月 或 2026-12-09 | 支持按本地创建日期查找，也会匹配正文中的规范日期 |

搜索范围包括标题、项目、日期、用户提问和助手可见文字。每个会话 ID 只返回一条，最多显示相关度最高的 30 条。支持截词和分开输入多个词。没有近义词模型，不能保证只凭概念就找到原话。日期按创建时间显示。项目优先使用 Codex 项目名，缺失时取工作目录末级名称。归档结果带小图标。

## 本地数据与限制

- 通过官方 stdio App Server 使用 getAuthStatus、thread/list、project/list、thread/items/list。旧格式用 thread/turns/list。列表限定 currentAccountOnly 和 useStateDbOnly。不会恢复、修改、删除会话或发起模型回合。
- 由于 [App Server 的账号过滤对旧记录有例外](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md)，只校验 API 列出的授权文件首条元数据和文件状态，支持 .jsonl 和 .jsonl.zst。解析 CODEX_HOME 和 sessions、archived_sessions 的真实路径，包括迁移后的目录联接。不会检索备份或遍历磁盘。
- 只看 auth.json 的文件状态，不读取令牌。须有一条受当前账号限制且包含两个创建者标识的记录作为身份依据。旧会话的创建者与工作区必须都匹配。缺失证明、API Key 登录、无可用本地账号文件、CLI 低于 0.180 或接口不兼容时会拒绝或跳过，绝不自动扩大范围。
- 只读取用户与助手的文本字段。排除工具、系统指令、隐藏推理、附件字段及常见注入标记，在写入前过滤常见凭证格式。无法可靠识别自由文本中的所有未知秘密。SQLite 含经过滤的可见文本，未做数据库加密。请勿同步、上传或分享索引和面板链接。
- 默认数据根目录为 D:\RecallPinData。每个 Windows 用户及 CODEX_HOME 组合有独立目录，程序为新目录设置当前用户及 SYSTEM 权限。请使用全新、独享的路径，已有目录可能包含其他显式授权。下一级再按账号与工作区的组合哈希分库。可在启动前设置 RECALLPIN_DATA_HOME 为本地固定盘的绝对目录。新配置不迁移旧索引。建议使用 NTFS，避免共享目录。
- 通过 SQLite FTS5 保存每条对话的不重复双字组合，之后检查原词并生成片段。首次建库时会逐步显示可用结果。打开面板或有检索请求时按需更新，持续使用期间约每 45 秒在下一次请求时检查改动。只重新抓取发生变化的会话。删除会话会在下次成功同步后从索引移除。目录请求失败不会当作空列表。损坏数据库在下一次准备索引时重建。
- 本地检索不调用 LLM、远程向量服务或付费 API。App Server 子进程关闭统计、更新检查、插件和代理回退，使用不可达的回环代理。不修改系统代理。官方安装器与宿主的网络行为由 Codex 管理，不代表整台电脑断网。
- 临时浏览器入口仅绑定 127.0.0.1 的随机端口，校验 Host、Origin 和随机令牌。查询使用 POST，不写访问日志或浏览器存储。链接含临时凭据，可能保留在终端或浏览器历史中，服务退出即失效。MCP 工具声明为仅应用可见，结果放在 _meta，不发送聊天消息。
- 打开时重新校验最近结果、当前账号及会话归属，仅交给 Windows 固定形式的 [Codex 官方会话链接](https://learn.chatgpt.com/docs/reference/commands#deep-links)。宿主是否展示归档正文取决于客户端，不自动解档。打开对话本身可能使客户端切换视图或更新已读状态。

## 卸载

从仓库市场安装的用户可在客户端的「插件 → 已安装」中卸载RecallPin，再按需移除市场。若使用 ZIP，等正在执行的任务结束，关闭RecallPin标签和临时服务，然后双击原安装目录的 Uninstall.cmd。卸载脚本会尝试停用可选的自启动项，再通过官方 CLI 移除本插件和专用市场。若修改过缓存位置或 CODEX_HOME，请先在原环境中执行 Disable-Panel.cmd。两种卸载方式均保留历史及本地明文索引。若也要移除本地缓存，在退出服务后删除自己在 D:\RecallPinData 下的RecallPin缓存子目录，或自定义数据目录中的对应子目录。不要删除 CODEX_HOME、sessions 或 archived_sessions。最后可移除解压文件夹。

## 验证与排错

- [本机测试报告](verification.md) 记录哪些操作在真实客户端完成，哪些只做了模拟。
- 在解压目录运行 `python -B -m unittest discover -s tests -v`。这些测试仅使用合成数据。运行 `python -B tests/verify_restart.py` 可在独立 D 盘临时配置中做三轮冷启动测试，不会重启桌面客户端。Node.js 仅用于模拟 MCP Apps 前端握手，缺少时会跳过该项。
- 搜索暂时不可用时，检查 Python 版本、本地登录、可写 D 盘和客户端版本。单条 API 响应上限 16 MiB，单次调用超时 25 秒。异常会中断该轮读取，避免占用过多内存。已写入的完整记录可在下次增量更新时复用。
- 面板复用 [官方 Plugin Extensions](https://developers.openai.com/plugins/build/extensions)、[MCP Apps](https://github.com/modelcontextprotocol/ext-apps) 和 [本地插件市场](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually)。[内置浏览器说明](https://learn.chatgpt.com/docs/browser#preview-a-page) 提供在对话侧边打开本机页面的步骤。


## 本机诊断

正常使用时不记录搜索词、结果或插件调用历史。可通过 `python -B tests/probe_desktop.py arm` 打开 24 小时的本机入口检查，`status` 检查阶段，`off` 停止并移除标记。每个阶段只保存一个空文件，记录最近一次触发时间。独立的重启核验只有另行安排时才会运行，使用目标 ID 的摘要核对指定案例，在本机写出结果。不会退出应用、切换会话或提交提问。

