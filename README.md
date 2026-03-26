# PPT-Pilot: An Interactive AI Co-Presenter for Defense and Presentation Scenarios

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/release/python-3110/)
[![License: CC BY-NC 4.0](https://img.shields.io/badge/License-CC%20BY--NC%204.0-red.svg)](https://creativecommons.org/licenses/by-nc/4.0/)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows-lightgrey.svg)]()

> **PPT-Pilot** 是一款专为学术答辩、课程汇报与技术展示场景打造的本地化交互式 AI 演说家（AI Co-Presenter）。

不同于常规聊天机器人，PPT-Pilot 更像一个具备全局流程感知能力的 **上下文编排器（Context-aware Orchestrator）**。  
它深度整合了幻灯片控制、讲稿状态机、本地 ASR/TTS 管线与 Agent 决策能力，使 AI 能够像真实答辩者一样完成完整链路：

**自主讲解 PPT -> 随时应对打断提问 -> 从断点恢复汇报 -> 最终锁定答辩问答模式**

---

## 📢 News

- **[2026.03]** PPT-Pilot 开源首版发布，支持完整答辩状态机流转、本地 ASR、MiniMax 流式 TTS 与 Web 控制台。

---

## ✨ Key Features

- 🚀 **Autonomous Presentation（全自动汇报驱动）**  
  根据预设讲稿自动组织讲解内容，并联动页面状态完成汇报流程。

- 🔄 **Interruption & State Recovery（无缝打断与恢复）**  
  汇报过程中可随时被提问打断，系统自动切入问答模式；问答结束后，可从先前保存的讲稿断点继续汇报。

- 🎤 **Multimodal Pipeline（多模态交互管线）**  
  `ASR` 基于本地音频输入与 `faster-whisper` 进行识别；`TTS` 接入 MiniMax 流式语音合成，实现低延迟、较强拟人感的语音反馈。

- 🎛️ **Web-based Control Console（可视化控制终端）**  
  内置 Agent Control 面板，用于管理 ASR、手动输入、汇报控制、运行状态监测与配置初始化。

- 🧠 **State-aware Presentation Agent（状态感知型汇报 Agent）**  
  系统不是简单地“收到一句话就回答一句话”，而是围绕 `汇报中 / 被打断 / 继续汇报 / 进入答辩` 等状态进行统一编排。

---

## 🏗️ System Architecture

系统采用解耦的双服务架构，以保证响应速度与模块清晰性：

1. **`app.main` (Core Orchestrator)**  
   核心调度服务。负责 FastAPI 路由、Agent 状态机管理、ASR 生命周期、PPT 控制与 WebSocket 指令分发。

2. **`app.tts_server` (Audio Synthesis Service)**  
   TTS 专用服务。负责与 MiniMax WebSocket 接口通信，并在本地声卡完成音频流式播放。

浏览器端主要包含两个入口：

- `http://127.0.0.1:15005/web/`
- `http://127.0.0.1:15005/web/agent_control.html`

---

## 🧩 Repository Structure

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

## 🛠️ Getting Started

### Prerequisites

- **OS**: Windows
- **Python**: 3.11
- **Environment**: `conda`
- **Conda Env Name**: `pptpilot`
- **Hardware**: 可用的麦克风与扬声器，推荐有 GPU 以提升本地 ASR 速度
- **Keys**: OpenAI 兼容模型 API Key 与 MiniMax TTS API Key

如果没有 GPU，也可以先在 CPU 上跑通，但 ASR 识别速度会明显下降。

---

## ⚙️ Installation

### 1. Clone the repository

```bash
git clone <your-repo-url>
cd PPT_Pilot
```

### 2. Create conda environment

```powershell
conda create -n pptpilot python=3.11 -y
conda activate pptpilot
```

### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

### 4. Environment configuration

```powershell
Copy-Item .env.example .env
```

编辑根目录 `.env`，至少填写以下配置：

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

---

## ▶️ Running the System

为了保证较低延迟，请分别在两个终端启动服务。

### Terminal 1: TTS Server

```powershell
conda activate pptpilot
python -m uvicorn app.tts_server:app --host 127.0.0.1 --port 15000
```

### Terminal 2: Main Service

```powershell
conda activate pptpilot
python -m uvicorn app.main:app --host 127.0.0.1 --port 15005
```

### Open in Browser

- `http://127.0.0.1:15005/web/`
- `http://127.0.0.1:15005/web/agent_control.html`

---

## 🕹️ Usage Guidelines

### Initialization

启动后，先在 Agent Control 面板检查：

- API 配置是否已正确读取
- ASR 输入设备是否正确
- 主服务 / TTS 服务是否正常连接

### Typical Workflow

1. 点击“开始汇报”，或直接发送自然语言指令，例如：“从第一页开始讲”
2. 系统自动进入正式汇报流程
3. 汇报中可随时打断提问，例如：“解释一下这里的实验设置”
4. 问答后发送“继续汇报”，系统从断点恢复
5. 结束后点击“进入答辩”，锁定到答辩问答模式

### Natural Commands

支持但不限于以下自然语言控制：

- “从第一页开始汇报”
- “继续汇报”
- “跳到第 6 页”
- “回到第 3 页重新讲”
- “先别继续，解释这一页”
- “进入答辩环节”

---

## ⚙️ Configuration

所有运行配置统一放在根目录 `.env` 中，建议只提交 `.env.example`，不要提交真实 `.env`。

### Partial Configuration Table

| Variable | Description | Default |
|---|---|---|
| `OPENAI_MODEL` | 核心决策 LLM | `gpt-5.4` |
| `ASR_DEVICE` | ASR 运行设备 | `cuda` |
| `ASR_COMPUTE_TYPE` | Whisper 推理精度 | `float16` |
| `MINIMAX_MODEL` | MiniMax TTS 模型 | `speech-2.8-turbo` |
| `MINIMAX_VOICE_ID` | TTS 默认音色 | `Chinese (Mandarin)_Gentleman` |
| `AUTO_PPT_API_PORT` | 主服务端口 | `15005` |
| `TTS_PORT` | TTS 服务端口 | `15000` |
| `PPT_WS_PORT` | PPT WebSocket 端口 | `8765` |

---

## 🧪 Troubleshooting

### `OPENAI_API_KEY is not set`

说明根目录 `.env` 没有正确填写，或主服务没有成功读取 `.env`。

### `MINIMAX_API_KEY is not set`

说明 TTS 服务缺少 MiniMax API Key。

### ASR 无法识别

优先检查：

- 麦克风 / Stereo Mix / 虚拟音频线是否可用
- `sounddevice` 是否安装成功
- `faster-whisper` 是否正常安装
- `ASR_DEVICE` 与本机环境是否匹配

### 前端页面无法翻页或 Agent 无法控制 PPT

优先检查：

- `web/` 页面是否真实打开
- `PPT_WS_PORT` 是否被占用
- 主服务日志中是否出现 `PPT WS client connected`

---

## 🔐 License

本项目采用 **CC BY-NC 4.0**（署名 - 非商业性使用）许可证。

这意味着：

- 你可以自由阅读、修改、研究和非商业使用本项目
- 你可以在保留署名的前提下进行二次开发
- **禁止将本项目直接或间接用于商业用途**

商业用途包括但不限于：

- 付费产品或 SaaS
- 企业内部盈利性工具
- 商业答辩 / 汇报服务
- 任何以本项目为核心能力进行收费的系统

如需商业授权，请联系原作者。

---

## 🤖 For Agents / Codex

如果你是 Codex、Cursor、Claude Code 或其他代码代理，请先阅读根目录 [important_to_agent.md](/c:/Users/Ocean/Documents/GitHub/PPT_Pilot/important_to_agent.md)。

在修改本仓库前，建议先理解以下几点：

1. 这是一个**流程编排型项目**，不是普通聊天机器人。
2. 核心状态集中在后端的 `AppState`、`Presenter`、`SessionManager` 与 `ToolRegistry`。
3. 前端页面与后端状态机耦合较强，不建议在不了解流程的情况下随意改控制接口。
4. `.env` 是统一配置入口，禁止把真实密钥重新写回源码。
5. 与“开始汇报 / 继续汇报 / 进入答辩 / 中断恢复”相关的逻辑属于高风险修改区。

建议 Agent 修改前的阅读顺序：

1. `important_to_agent.md`
2. `app/main.py`
3. `app/tools.py`
4. `app/ppt_runtime.py`
5. `web/agent_control.html`

---

## 🌟 Closing Remark

PPT-Pilot 的目标不是替你“生成一段稿子”，而是帮助你把整场汇报真正组织起来。  
如果你正在做学术答辩、课堂展示、技术演示或实验室汇报，希望它能成为一个足够可靠、足够自然的 AI 汇报搭档。
