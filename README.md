<p align="center">
  <img src="./media/recallpin-hero.png" width="100%" alt="RecallPin — Local conversation search for Codex on Windows">
</p>

<p align="center">
  <strong>Find old Codex chats with just a few words you remember.</strong><br>
  忘了聊天标题？输入还记得的几个字，从 Codex 历史消息里找回原对话。
</p>

<p align="center">
  <a href="https://github.com/Yindfeng/RecallPin/releases/download/v0.2.2/RecallPin-0.2.2-Windows.zip"><img src="./media/download.svg" height="48" alt="Download for Windows · 下载 Windows 版"></a>&nbsp;&nbsp;
  <a href="#install"><img src="./media/setup.svg" height="48" alt="Installation · 安装教程"></a>
</p>

<p align="center">
  <sub>Windows &nbsp;·&nbsp; v0.2.2 &nbsp;·&nbsp; Python 3.14+ &nbsp;·&nbsp; <a href="https://github.com/Yindfeng/RecallPin/releases/download/v0.2.2/RecallPin-0.2.2-Windows.sha256">SHA-256</a> &nbsp;·&nbsp; <a href="#privacy">Privacy / 隐私</a> &nbsp;·&nbsp; <a href="./docs/verification.md">Tests / 测试</a></sub>
</p>

<p align="center">
  <a href="https://github.com/user-attachments/assets/9cd91371-a9b7-422e-9cd2-4621cf5996c7"><img src="./media/film.jpg" width="100%" alt="Watch the RecallPin film · 观看 24 秒宣传短片"></a><br>
  <sub><a href="https://github.com/user-attachments/assets/9cd91371-a9b7-422e-9cd2-4621cf5996c7">Watch the film · 观看短片</a> &nbsp; / &nbsp; <a href="https://github.com/Yindfeng/RecallPin/releases/download/v0.2.2/RecallPin-Film-1080p60.mp4">1080p60 ↓</a> &nbsp; / &nbsp; 00:24 &nbsp; / &nbsp; Sound on · 建议开启声音 &nbsp; / &nbsp; Synthetic conversations · 合成对话</sub>
</p>

## Find a conversation · 找回一段对话

You remember building a tea website. The chat title translates to “Revise the assignment brief.” Search for **茶叶网页** and RecallPin can find **茶叶** and **网页** in separate messages from that same conversation. Select a result to open the original chat.

只记得做过茶叶网页，标题却是「修改课程作业的说明」。在侧栏打开 RecallPin，输入 **茶叶网页**。即使两个词分散在不同轮次，结果也会按对话合并。看一眼高亮片段，点一下就能回去。

<p align="center">
  <img src="./docs/dark.jpg" width="46%" alt="Two-character Chinese search in dark mode">&nbsp;&nbsp;<img src="./docs/light.jpg" width="46%" alt="Combined terms found in an archived conversation in light mode">
</p>

| Search · 搜索 | What matches · 匹配范围 |
| --- | --- |
| `茶叶` · `Oolong` | Titles, projects and visible text · 标题、项目、用户和助手的可见文字 |
| `商品 Oolong` | Both terms in one conversation · 同一对话里的中英文关键词 |
| `2026-12` | Local creation month, including archives · 按本地创建月份检索，包含归档 |

**↑ ↓** Select · 选择　 **Enter** Open · 打开　 **Esc** Clear · 清空

<a name="install"></a>

## Installation · 安装教程

You need Windows, Codex desktop signed in with ChatGPT, local history with verifiable ownership, Codex CLI 0.180+ and Python 3.14+ on PATH with SQLite 3.43+ and FTS5. No API key is required for search.

请先用 ChatGPT 账号登录 Windows 版 Codex。需要能核对归属的本地历史，Codex CLI 至少 0.180，系统的 `python` 命令应能运行 Python 3.14 或更高版本，并包含 SQLite 3.43+ 和 FTS5。

> **Storage · 存储**　The default is `D:\RecallPinData`. Without a writable D drive, set the Windows user variable `RECALLPIN_DATA_HOME` to an absolute path in a private, non-synced local folder before installation.  
> 默认把索引放在 D 盘。没有可写的 D 盘时，请先将上述用户环境变量设置为本机独享、不同步的固定盘目录，使用绝对路径。等正在执行的任务结束后再正常重开 Codex，使变量生效。

1. **Download · 下载**　Verify the ZIP against the SHA-256 file. Extract the entire folder to a permanent location.  
   核对校验值后完整解压，保留隐藏文件。安装后不要移动解压目录。
2. **Install · 安装**　Run `Install.cmd` once. It registers the local marketplace and installs RecallPin through the Codex CLI.  
   双击 `Install.cmd`，等待安装完成。默认不添加 Windows 自启动。
3. **Pin · 固定**　Open **Plugins → Installed → RecallPin** and choose **Pin to sidebar** where available.  
   打开 **插件 → 已安装 → RecallPin**，选择「固定到侧栏」。入口位置由客户端决定。
4. **Search · 搜索**　Click RecallPin and start typing. There’s no message to send.  
   点击侧栏中的 RecallPin，输入关键词即可。首次建立索引需要一点时间。

<a name="privacy"></a>

## Privacy · 隐私说明

- **Local search · 本机搜索**　RecallPin uses the local Codex App Server and SQLite. Search does not send queries or the index to an LLM, an embedding service or a RecallPin server. Codex manages its own sign-in and network traffic.  
  检索在本机完成，不调用付费模型，不上传搜索词或索引。客户端自身的登录和联网行为由 Codex 管理。
- **Scope · 读取范围**　Only conversations attributable to the current account are eligible. Hidden reasoning, system prompts, tool output and attachment contents are excluded. Older records without enough ownership information are skipped.  
  只索引能确认归属的记录，不索引隐藏推理、系统提示、工具输出或附件正文。归属不足的旧记录会跳过。
- **Plaintext · 明文索引**　The database stores filtered visible text. Secret filtering is imperfect. Keep the data folder private and out of cloud sync, Git and bug reports.  
  索引保存过滤后的明文消息，无法保证识别所有敏感信息。请勿共享、同步或提交索引。

### Uninstall · 卸载

Close RecallPin after active tasks finish, then run `Uninstall.cmd` in the original folder. History and the local index remain. To erase the index, remove only your RecallPin cache subfolder after closing the plugin.

等任务完成后关闭插件，双击原目录的 `Uninstall.cmd`。卸载保留聊天和索引。如需清除索引，请仅删除 RecallPin 数据目录中属于自己的缓存子目录，保留 Codex 历史目录。

[Technical notes · 技术细节](./docs/usage.md)　·　[Verification · 验证记录](./docs/verification.md)

<sub>Independent community project for Windows. Not affiliated with OpenAI. 个人开发的 Windows 插件，与 OpenAI 无隶属关系。</sub>
