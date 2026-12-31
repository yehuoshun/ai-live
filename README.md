# ai-live · AI 直播最小可播链路

一个纯本地、零外部服务的 AI 虚拟主播原型：**2D 皮套 + 音频驱动口型 + 弹幕回复播报**。
当前里程碑：链路跑通（能说话、嘴会动、能接弹幕），美术是自绘的 Canvas 参数化角色，后续可替换为 Live2D 模型。

![预览](docs/preview.png)

## 一条命令跑起来

```
cd ai-live
start.bat            :: 等价于 node server.mjs；Linux/macOS 用 node server.mjs
```

然后浏览器打开 <http://127.0.0.1:8788/puppet.html>：

1. 点「开始」解锁声音（浏览器自动播放策略要求一次手势）；
2. 点右上角「试说一句」，皮套会念一句测试台词，嘴随音量开合；
3. 服务每次启动都会在终端生成一枚新 API Token；将它设置为 `AI_LIVE_TOKEN` 后，本机程序通过 Bearer 请求头调用受保护接口。浏览器页面使用 HttpOnly 同源会话 cookie，不需要复制 token。

## 架构

```
  外部（弹幕机器人 / 定时任务 / curl）
        │  POST /say {text}
        ▼
  server.mjs ── 串行队列 ── python -m edge_tts ──► tmp/*.mp3
        │  SSE /events 推 {type:"say", url, text}
        ▼
  public/puppet.html + puppet.js
        ├─ fetch 音频 → decodeAudioData → AnalyserNode 取 RMS
        └─ Canvas 绘制：口型/眨眼/呼吸/头微动/字幕
```

- **口型来源是音频本身**（AnalyserNode 实时 RMS），不是定时动画，所以和 TTS 音色、语速天然对齐。
- TTS 走 Edge TTS（`pip install edge-tts` 后用 `python -m edge_tts`），免费、无额度概念；换本地 GPT-SoVITS 只需改 `server.mjs` 里的 `runTts()`。
- 服务只监听 `127.0.0.1`，不对外暴露。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/session` | 仅接受本机同源请求，创建 HttpOnly 会话 cookie |
| GET / POST | `/say` | 需会话 cookie 或 `Authorization: Bearer <token>`；body `{"text":"...","voice":"可选"}`，文本上限 300 字 |
| GET | `/say?text=...` | 需鉴权；同上，避免将 token 放入 URL |
| GET | `/events` | 需鉴权；SSE 流，事件 `hello` / `say` / `error` |
| POST | `/danmaku` | 需鉴权；只做右侧浮层展示，**不进 TTS 队列、不占播报** |
| GET | `/pilot/*` | 需鉴权；主持机器人收取弹幕和播放状态 |
| GET | `/health` | 回环可读的服务状态、当前队列长度、SSE 连接数 |
| GET | `/audio/<文件>` | 需鉴权；播放已合成音频 |

命令行测试：

```powershell
$env:AI_LIVE_TOKEN = '<本次启动终端显示的 64 位 token>'
curl.exe -X POST http://127.0.0.1:8788/say -H "Authorization: Bearer $env:AI_LIVE_TOKEN" -H "Content-Type: application/json" -d "{\"text\":\"测试一句\"}"
```

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `PORT` | 8788 | 监听端口 |
| `TTS_VOICE` | zh-CN-XiaoxuanNeural | Edge TTS 音色，可用 `python -m edge_tts --list-voices` 查 |
| `TTS_RATE` | +0% | 语速，如 `+10%` / `-10%` |
| `PYTHON` | python | Python 解释器路径 |
| `MAX_CHARS` | 300 | 单条播报字数上限 |
| `TTS_TIMEOUT_MS` | 45000 | 单条合成超时 |
| `AI_LIVE_TOKEN` | 无 | 本次服务启动时打印的 API Token；供 `pilot.mjs`、`danmaku_client.py` 等本机程序使用 |

## 本地自主节目：给自己起艺名

1. 启动上述本地服务并点页面「开始」。不要连接 B 站房间、开启 OBS 推流或同时启动规则回复机器人。既有 Edge TTS 会向其语音服务发送口播文本；这不是完全离线的语音合成。
2. 在本机启动已加载中文对话模型的 OpenAI 兼容服务（支持 `/models`、`/chat/completions` 和 JSON 输出）；示例 `$env:AI_LIVE_MODEL_BASE='http://127.0.0.1:1234/v1'`，默认 Ollama 的 `http://127.0.0.1:11434/v1`。只接受数字回环地址；有多个模型时将 `AI_LIVE_MODEL` 设为确切的模型 ID。
3. 在第二个终端设置 `$env:AI_LIVE_TOKEN='<本次启动显示的 token>'` 后运行 `node bots/pilot.mjs`。无需先发弹幕；五分钟后自动停止，也可以按 Ctrl+C 停止新的轮次。已经交给语音服务的最后一句可能继续播完。缺模型、JSON 无效或播报失败会明确退出，不用样例顶替。自定义舞台端口时用 `AI_LIVE_STAGE` 指定回环地址。
4. 先让主持独自说几轮，再从第三个 PowerShell 窗口插话；给 `/danmaku` 请求加上 `Authorization: Bearer $env:AI_LIVE_TOKEN`。主播可以接、暂缓或不接，不要求逐条回答。
5. 终端和 `AI_LIVE_DATA`（工作区布局默认 `data/ai-live`）下的每场独立 JSONL 记录轮次、模型更新的记忆、插话编号与取舍、合成确认号及结束原因。合成成功不等于浏览器已经播放；听感请在本地页面确认。长期记录可能含口播转述的聊天内容，请勿发布。

离线逻辑测试：`node --test bots/pilot.test.mjs`。测试夹具只验证记忆与取舍，不代表真实生成或五分钟试播通过。

### 无本机模型时：由当前会话模型逐轮主持

这是显式替代入口，不会在本地模型失败后自动启用。需要有文件工具的模型会话主动参与整场，不能无人值守，也不是本机推理。回环舞台不会连接直播平台；交给会话模型的内容由该会话供应商处理，只使用模拟弹幕。

```powershell
# 终端 A（Windows 已安装中文桌面语音时可全程使用本机 SAPI；否则沿用 Edge）
$env:AI_LIVE_TTS='sapi'
node server.mjs
# 浏览器打开 http://127.0.0.1:8788/puppet.html 并点开始。
# 终端 B（仓库根目录）
$env:AI_LIVE_SESSION_DIR='../../tmp/ai-live'
node bots/pilot.mjs
```

把终端 B 打印的本场唯一 `session-…` 目录交给当前模型，要求它逐轮读取新出现的 `request-001.json` 等文件，按其中 messages 即时生成结构化回答；以 UTF-8 先写同目录 `answer-001.part` 再改名 `answer-001.json`，编号与请求严格对应。每轮最多等 60 秒，不要预先批量填答案，也不要手工投 `/say`。五分钟到期或 Ctrl+C 后停止；恢复默认入口请移除环境变量 `AI_LIVE_SESSION_DIR`。请求/回答在临时目录，保留前先检查内容。

复验分两场：第一场全程静默；第二场重启 pilot，从开场计时 90 秒发一条与名字相关的建议，150、155 秒发相同的无关问题。在每场 JSONL 对照 chatId、decision、speech、sayId 和 stop；到时退出、音频合成和实际播放是三个不同指标。既有版本试播在会话模型临时桥接下两场各 300 秒、8 轮，实际音频各约 118/120 秒；不是默认本机模型成功，也不是连续五分钟发声。新入口保留同样的模型消息及回环 `/say` 契约，Windows SAPI 输出 WAV。

### 测量插话到开口的延迟

单舞台、单个已解锁声音的皮套页面下，主持每 150ms 看一次上一句话的 Web Audio 回执。收到自然结束回执就取下一批弹幕，不切断声音，也不重播上一句。没有开始回执时沿用字数估时并记 `play-unobserved`；已有开始却长时间没有结束时停止积累播报。多窗口不作同步保证。模型本身的耗时、排在前面的弹幕和合成时间仍计入等待。

JSONL 按 `chatId` 对齐 `arrivedAt → requestedAt → decidedAt`。只有 `take` 的 `play-start.replyTo` 引用该弹幕，`sayId` 对应浏览器的 `startedAt`（音频上下文 running 且已调用 start，不证明扬声器有声）。`skip` 或 `defer` 的本轮节目声音不是对它的回复；没有播放回执不是零延迟。已投递的最后一句若跨过节目截止时间，回执可能只留在舞台的 `/pilot/playback?id=…` 最近 128 条记录中。

Windows + Edge + 中文桌面 SAPI 环境中，从仓库根运行 `node bots/measure-boundary.mjs`。它以测试夹具在第一句播放中注入一条弹幕，输出四个毫秒时间戳；不连接平台、不检验模型文采。一次旧估时/新回执配对测量：上一句结束至下一请求 1089/22ms，到达至下一次开口 5191/4132ms；这是单次样本，不是延迟承诺。

## OBS 推流接入

1. 装 OBS Studio（<https://obsproject.com>）；
2. 加一个**浏览器**源：URL `http://127.0.0.1:8788/puppet.html?clean=1&auto=1`，尺寸 1080×1350；
3. 勾选「关闭源时关闭页面」；页面 `body` 本身是透明的，OBS 浏览器源默认透明采集，若出现黑底，在该源的「自定义 CSS」里写 `body { background: transparent; }`；
4. 声音：OBS 28+ 的浏览器源有「控制音频通过 OBS 播放」，勾上后皮套的声音直接进推流；或改用「应用程序音频采集」抓 Edge/Chrome；
5. 浏览器源没有点击手势，Chromium 通常允许自动播放；若无声，先在普通浏览器打开同一 URL 点一次「开始」，再切回 OBS。

## 目录

```
ai-live/
  server.mjs          本地服务（静态 + /say + SSE + /health），零 npm 依赖
  public/puppet.html  皮套页面（OBS 浏览器源指向这里）
  public/puppet.js    Canvas 渲染 + 音频 RMS 口型 + SSE 桥
  bots/               弹幕接入与回复（另一条线，见 bots/README）
  # 音频临时目录可用 AI_LIVE_TMP 指定（工作区布局默认在仓库外的 tmp/ai-live）
  start.bat           一键启动
```

## 已知限制 / 下一步

1. **不是 Live2D**：现在是自绘 Canvas 角色（参数化：口型/眨眼/呼吸/头部微动）。换真 Live2D 需要 `pixi-live2d-display` + Cubism Core + 模型文件，本机 `cdn.jsdelivr.net`、`raw.githubusercontent.com` 均不可达，得先解决素材来源（npm 包或手工下载）。接进来时只需实现 `PuppetAdapter`，把 RMS 映射到 `ParamMouthOpenY`。
2. **口型是音量包络**，不是音素对齐：中文四声/闭唇音会有轻微不同步，观感上可接受；要更准可上 wav2lip/音素对齐，成本高一个量级。
3. **长文本**由调用方切句（单条 ≤300 字），服务端串行排队，不会叠音。
4. **TTS 是 Edge 云端**（不占额度但要联网）。完全离线请换成本地 GPT-SoVITS：改 `runTts()` 成 POST 到 `http://127.0.0.1:9880/tts` 即可，接口形状一致。
5. 音频文件留在 `tmp/`，重启后旧文件仍在（不自动清理，按工作区约定删除需人工确认）。

## 贡献

欢迎 PR，尤其是这几件：**Live2D 适配器**、长文本自动切句、弹幕回复接本地 LLM、OBS 场景文件一键导入、更多 TTS 后端。
跑起来的方式、每个任务的入口文件和约定都写在 [CONTRIBUTING.md](CONTRIBUTING.md)。许可 MIT。

## 安全

- 仅监听 127.0.0.1；不做公网暴露。
- 弹幕凭据只从本地 `config/bilibili.txt`（或 `--cookie-file` 指定的路径）读，代码与日志里不出现内容。
