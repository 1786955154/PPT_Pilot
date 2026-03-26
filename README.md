# PPT Pilot

<div align="center">

### 🎤 An Agentic Presentation Copilot for Report, Interruption, and Defense QA

让 PPT 不再只是“翻页素材”，而是一个可被 Agent 驱动、可被语音中断、可在答辩中恢复上下文的 **智能汇报系统**。

</div>

---

## ✨ Overview

**PPT Pilot** 是一个面向汇报 / 答辩场景的本地 Agent 系统。  
它把以下能力串成了一条完整链路：

- 🧠 LLM Agent：理解指令、决定讲解 / 跳页 / 问答 / 恢复
- 🖥️ PPT Web 前端：承载页面展示、翻页与讲稿同步
- 🔊 MiniMax TTS：负责语音播报与流式播放
- 🎙️ Local ASR：负责麦克风 / 系统输入监听与语音转文字
- 🔁 状态机编排：支持“汇报中 -> 被打断 -> 问答 -> 继续汇报 -> 进入答辩”

这个项目的重点不是“一个聊天机器人”，而是一个能管理整场汇报流程的 **presentation orchestrator**。

---

## 🏆 What Makes It Different

和普通的对话式 Demo 不同，PPT Pilot 更接近一套“答辩工作台”：

- **流程感强**：不是一句问一句答，而是完整管理汇报节奏
- **支持中断恢复**：汇报被打断后，可以从保存断点继续
- **支持最终答辩锁定**：汇报结束后进入答辩态，不再误回到正式汇报
- **前后端联动**：PPT 页面、讲稿、TTS、ASR、Agent 是联动的，不是孤立组件拼装
- **本地可控**：适合实验室、课堂、答辩排练、本地演示机等场景

---

## 🧩 System Architecture

项目默认由两个 Python 服务组成：

1. `app.main`
负责 FastAPI 主服务、Agent 编排、ASR 生命周期、PPT WebSocket 通信，以及静态页面托管。

2. `app.tts_server`
负责与 MiniMax WebSocket TTS 交互，并在本地侧播放音频。

浏览器端主要有两个入口：

- `http://127.0.0.1:15005/web/`
- `http://127.0.0.1:15005/web/agent_control.html`

整体交互链路如下：

```text
User / Voice
   -> Agent Control
   -> FastAPI (app.main)
   -> Agent Runtime + Tool Calls
   -> PPT Control / Presentation State
   -> MiniMax TTS / Local ASR
   -> Browser PPT UI
```

---

## 🚀 Core Features

- 自动从第 1 页或指定页开始汇报
- 自动按讲稿分段播报
- 支持“继续汇报”与断点恢复
- 支持中途插入问答
- 支持“结束汇报，进入答辩”
- 支持本地 ASR 自动监听
- 支持“按住说话，松开发送”
- 支持 Agent Control 面板调试
- 支持统一从根目录 `.env` 管理配置

---

## 📂 Repository Structure

```text
app/                   FastAPI 主服务、状态机、Agent、ASR/TTS 调度
app/tts_server.py      MiniMax TTS 本地服务
web/                   PPT 页面、控制面板、前端交互
skills/                给 Agent 的技能/知识目录
.env                   本地真实配置（不要提交）
.env.example           开源模板配置
important_to_agent.md  给 Codex / Agent 的项目说明
requirements.txt       Python 依赖
```

---

## ⚙️ Environment Requirements

- Windows 优先
- Python `3.11` 或 `3.12`
- 可用的输入设备（麦克风 / Stereo Mix / 虚拟音频线等）
- 可用的输出设备
- OpenAI 兼容模型接口
- MiniMax TTS API Key

如果你没有 GPU，也可以先用 CPU 运行，只是 ASR 会慢很多：

```env
ASR_DEVICE=cpu
ASR_COMPUTE_TYPE=int8
```

---

## 🛠️ Quick Start

### 1. Clone

```powershell
git clone <your-repo-url>
cd PPT_Pilot
```

### 2. Create venv

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

### 4. Prepare `.env`

```powershell
Copy-Item .env.example .env
```

至少需要填写这些变量：

```env
OPENAI_API_KEY=your_openai_key
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-5.4

MINIMAX_API_KEY=your_minimax_key
MINIMAX_WS_URL=wss://api.minimax.io/ws/v1/t2a_v2
MINIMAX_MODEL=speech-2.8-turbo
MINIMAX_VOICE_ID=Chinese (Mandarin)_Gentleman

AUTO_PPT_API_HOST=127.0.0.1
AUTO_PPT_API_PORT=15005

TTS_HOST=127.0.0.1
TTS_PORT=15000
TTS_BASE_URL=http://127.0.0.1:15000

PPT_WS_HOST=127.0.0.1
PPT_WS_PORT=8765
```

### 5. Start TTS server

```powershell
python -m uvicorn app.tts_server:app --host 127.0.0.1 --port 15000
```

### 6. Start main service

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 15005
```

### 7. Open browser

- `http://127.0.0.1:15005/web/`
- `http://127.0.0.1:15005/web/agent_control.html`

---

## 🎬 Typical Workflow

1. 启动 `app.tts_server`
2. 启动 `app.main`
3. 打开 `web/` 页面
4. 打开 `agent_control.html`
5. 在控制面板检查 `.env` 配置、ASR 设备和连接状态
6. 点击“开始汇报”或直接发送控制指令
7. 汇报过程中可被中断进入问答
8. 问答结束后点击“继续汇报”
9. 全部讲完后点击“进入答辩”

---

## 🧠 Natural Language Commands

用户可以对 Agent 说类似这些话：

- “从第一页开始汇报”
- “继续汇报”
- “跳到第 8 页，并从那里继续”
- “解释一下这一页的方法部分”
- “现在进入答辩问答”
- “回到第 5 页重讲”

---

## 🖥️ Deployment Notes

### Local deployment

最推荐的是本机双服务运行：

- 一个终端跑 `app.tts_server`
- 一个终端跑 `app.main`

这是当前延迟最低、最符合项目设计的方式。

### LAN deployment

如果你想让局域网内其他设备访问页面：

1. 把 `.env` 中的 `AUTO_PPT_API_HOST`、`TTS_HOST` 改成 `0.0.0.0`
2. 适当调整 `PPT_WS_HOST`
3. 前端访问地址改成部署机器的局域网 IP
4. 放通端口 `15005`、`15000`、`8765`

注意：  
当前 TTS 播放和 ASR 采集仍发生在服务端所在机器上，所以“可远程访问页面”不等于“多端共享音频设备”。

---

## 🔧 Configuration

所有配置统一放在根目录 `.env`。

常用项包括：

- `OPENAI_API_KEY`
- `OPENAI_BASE_URL`
- `OPENAI_MODEL`
- `MINIMAX_API_KEY`
- `MINIMAX_WS_URL`
- `MINIMAX_MODEL`
- `MINIMAX_VOICE_ID`
- `TTS_BASE_URL`
- `AUTO_PPT_API_HOST`
- `AUTO_PPT_API_PORT`
- `PPT_WS_HOST`
- `PPT_WS_PORT`
- `ASR_MODEL_SIZE`
- `ASR_DEVICE`
- `ASR_COMPUTE_TYPE`
- `ASR_RMS_THRESHOLD`

模板见根目录 `.env.example`。

---

## 🧪 Troubleshooting

### `OPENAI_API_KEY is not set`

说明根目录 `.env` 没填，或者服务没有正确读取它。

### `MINIMAX_API_KEY is not set`

说明 TTS 服务缺少 MiniMax Key。

### ASR 无法工作

优先检查：

- 输入设备是否存在
- `sounddevice` 是否安装正常
- `faster-whisper` 是否安装成功
- GPU / CPU 配置是否匹配机器环境

### 页面无法翻页或 Agent 无法控制 PPT

优先检查：

- `web/` 页面是否真的打开
- `PPT_WS_PORT` 是否被占用
- 主服务日志里是否出现 `PPT WS client connected`

---

## 🔐 Open-Source Safety Checklist

在公开仓库前，建议确认以下事项：

- 不要提交真实 `.env`
- 如果 key 曾经出现在代码或提交历史里，请立即轮换
- `.env.example` 只保留模板，不保留任何真实密钥
- 开源前再做一次全文检索，确认没有残留 `sk-...`、私有 URL、账号信息

---

## 🤖 For Agents / Codex

如果你是 Codex、Cursor、Claude Code 或其他代码代理，请先阅读根目录的 `important_to_agent.md`。

在修改本仓库前，请优先理解这些事实：

- 这是一个 **流程编排型项目**，不是普通聊天机器人
- 核心状态不只在前端，后端的 `AppState / Presenter / SessionManager / ToolRegistry` 才是主逻辑
- `web/` 页面与后端存在较强协同，不适合随意改接口含义
- `.env` 是统一配置入口，不要把真实 key 再写回代码
- 与“开始汇报 / 继续汇报 / 进入答辩 / 中断恢复”相关的行为，属于高风险修改区

建议 Agent 改动前先做：

1. 读 `important_to_agent.md`
2. 看 `app/main.py`
3. 看 `app/tools.py`
4. 看 `app/ppt_runtime.py`
5. 再决定改前端还是改状态机

---

## 📜 License

当前仓库还没有正式附带许可证。  
开源发布前建议补一个标准许可证，例如：

- `MIT`
- `Apache-2.0`
- `BSD-3-Clause`

---

## 💡 Closing Note

如果你正在做课堂展示、研究汇报、答辩排练、实验室演示，PPT Pilot 的目标不是替你“生成一段文本”，而是帮你把整场表达过程组织起来。

欢迎继续把它打磨成一个真正好用的答辩系统。 🌟
