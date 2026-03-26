# PPT Pilot

PPT Pilot 是一个面向答辩/汇报场景的本地编排器：它把幻灯片页面、讲稿、语音识别、语音合成和 LLM Agent 串起来，让系统能够自动讲解、被打断后进入问答、再从断点继续汇报。

它的核心目标不是单纯“聊天”，而是像一个真正的答辩者一样管理整场流程。

## 功能概览

- 自动按页播放讲稿，并支持继续下一页
- 演讲过程中可随时被打断，切入问答
- 问答后可从保存的断点恢复
- 汇报结束后可锁定到最终答辩问答模式
- 本地麦克风 ASR
- 基于 MiniMax 的流式 TTS
- 浏览器端 PPT 页面控制与状态回传
- 内置 Agent Control 面板，便于测试和调试

## 项目结构

```text
app/                  FastAPI 主服务、Agent 编排、PPT/ASR/TTS 调度
tts/                  MiniMax TTS 服务
ASR/                  本地 ASR 调试脚本
web/                  页面展示、控制面板、答辩页面
skills/               提供给 deep agent 的技能目录
.env                  本地实际配置，勿提交
.env.example          开源模板配置
important_to_agent.md 给 Codex / Agent 看的项目摘要
```

## 系统架构

项目默认由两个 Python 服务组成：

1. `app.main`
   负责主 API、Agent、ASR、PPT WebSocket、页面静态资源托管
2. `tts.minimax_tts_server`
   负责与 MiniMax WebSocket TTS 通信并在本地播放音频

浏览器端主要有两个入口：

- `http://127.0.0.1:15005/web/`
  幻灯片播放页
- `http://127.0.0.1:15005/web/agent_control.html`
  Agent 控制面板

## 环境要求

- Windows 优先，当前仓库更偏向本地桌面答辩场景
- Python 3.11 或 3.12
- 可用的麦克风输入设备
- 可用的扬声器输出设备
- OpenAI 兼容模型 API Key
- MiniMax TTS API Key

如果你没有 GPU，也可以先用 CPU 跑通，但 ASR 会慢很多。把 `.env` 里的：

```env
ASR_DEVICE=cpu
ASR_COMPUTE_TYPE=int8
```

## 快速开始

### 1. 克隆并进入项目

```powershell
git clone <your-repo-url>
cd PPT_Pilot
```

### 2. 创建虚拟环境

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
```

### 3. 安装依赖

```powershell
pip install -r requirements.txt
```

### 4. 配置环境变量

复制模板：

```powershell
Copy-Item .env.example .env
```

然后编辑根目录 `.env`，至少填这几个：

```env
OPENAI_API_KEY=your_openai_key
OPENAI_BASE_URL=https://api.openai.com/v1

MINIMAX_API_KEY=your_minimax_key

AUTO_PPT_API_HOST=127.0.0.1
AUTO_PPT_API_PORT=15005

TTS_HOST=127.0.0.1
TTS_PORT=15000
TTS_BASE_URL=http://127.0.0.1:15000

PPT_WS_HOST=127.0.0.1
PPT_WS_PORT=8765
```

### 5. 启动 TTS 服务

```powershell
python -m uvicorn tts.minimax_tts_server:app --host 127.0.0.1 --port 15000
```

### 6. 启动主服务

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 15005
```

### 7. 打开浏览器

打开：

- `http://127.0.0.1:15005/web/`
- `http://127.0.0.1:15005/web/agent_control.html`

## 如何使用

### 典型流程

1. 启动两个服务
2. 打开 `web/` 幻灯片页
3. 打开 `agent_control.html`
4. 在控制面板中检查 ASR 设备、运行状态
5. 点击开始答辩，或直接发送一条控制指令
6. 演讲中可以打断提问
7. 问答后让 Agent 继续讲

### Agent Control 常见操作

- 开始答辩
- 继续答辩
- 结束汇报并进入答辩问答
- 手动开始/停止 ASR
- 按住说话
- 发送自由文本给 Agent

### 对 Agent 常用的自然语言指令

- “从第一页开始讲”
- “继续”
- “回到第 5 页重新讲”
- “跳到第 8 页，先别继续”
- “现在进入答辩问答”
- “解释一下这一页的方法部分”

## 部署说明

### 本地部署

最推荐的方式就是本机双服务运行：

- 一个终端跑 `tts.minimax_tts_server`
- 一个终端跑 `app.main`

这样延迟最低，也最符合当前代码设计。

### 局域网部署

如果你要让局域网其他设备访问：

1. 把 `.env` 中的 `AUTO_PPT_API_HOST` 和 `TTS_HOST` 改成 `0.0.0.0`
2. 把 `PPT_WS_HOST` 改成实际可访问网卡地址，或先保持 `0.0.0.0` 再按实际情况测试
3. 把前端访问地址改成你的机器 IP
4. 放通防火墙端口：`15005`、`15000`、`8765`

注意：当前 TTS 播放和 ASR 采集仍然发生在服务所在机器上，所以“局域网可访问”不等于“多端共享音频设备”。

### 生产化建议

这个项目目前更像“本地答辩工作台”，不是典型的云原生无状态服务。开源后如果你想继续往可部署产品方向演进，建议优先做这些改造：

- 把本地音频输入输出与服务进程解耦
- 明确前端与后端协议，减少页面脚本里的隐式约定
- 为 WebSocket 和 Agent 状态机补测试
- 给配置项增加更清晰的校验和错误提示
- 增加启动脚本与健康检查

## 配置说明

所有配置都统一放在根目录 `.env`。

常用变量：

- `OPENAI_API_KEY`
- `OPENAI_BASE_URL`
- `OPENAI_MODEL`
- `MINIMAX_API_KEY`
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

模板见 [`.env.example`](/c:/Users/Ocean/Documents/GitHub/PPT_Pilot/.env.example)。

## 故障排查

### 1. 启动时报 `OPENAI_API_KEY is not set`

说明根目录 `.env` 没填或没被正确读取。

### 2. 启动时报 `MINIMAX_API_KEY is not set`

说明 TTS 服务缺少 MiniMax 密钥。

### 3. ASR 不能工作

优先检查：

- 麦克风是否存在
- `sounddevice` 是否正常安装
- `faster-whisper` 是否安装成功
- GPU/CPU 配置是否与机器匹配

### 4. 页面不翻页或 Agent 无法控制 PPT

优先检查：

- `web/` 页面是否真的打开了
- `PPT_WS_PORT` 是否被占用
- 主服务日志里是否显示 `PPT WS client connected`

## 开源安全建议

- 不要提交根目录 `.env`
- 如果你曾把真实 key 写进代码或提交历史，发布前务必旋转
- 建议把第三方 key 都当作已泄露处理一次

## For Agents / Codex

如果你是 Codex、Claude Code、Cursor Agent 或其他代码代理，请先读根目录 `important_to_agent.md`，再开始改仓库。

你最需要先知道的是：

- 这是一个“流程编排型”项目，不是单一聊天机器人
- 主状态机在 `app/`，核心对象是 `AppState`、`Presenter`、`SessionManager`、`ToolRegistry`
- 前端页面和后端 WebSocket 控制强耦合
- 配置统一来自根目录 `.env`
- 不要把真实密钥重新写回代码或提交到仓库

如果你要做改动，优先保持这些不变：

- 中断问答后可恢复
- 最后一页后锁定答辩问答
- 页面跳转与讲稿状态一致
- TTS/ASR 的本地设备行为不被误改

## License

开源前请自行补充许可证，例如 `MIT`、`Apache-2.0` 或你需要的其他许可证。
