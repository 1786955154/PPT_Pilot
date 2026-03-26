# Important To Agent

这个文件是给代码代理看的，不是给普通用户看的。

## 一句话概括

这是一个“答辩流程编排器”，不是普通聊天应用。它的目标是让 Agent 像真人答辩者一样控制 PPT、播放讲稿、处理中断问答、并在合适的时候恢复演讲。

## 先读哪里

建议按这个顺序理解代码：

1. `app/models.py`
2. `app/config.py`
3. `app/main.py`
4. `app/ppt_runtime.py`
5. `app/tools.py`
6. `app/agent_runtime.py`
7. `app/asr_service.py`
8. `app/tts_service.py`
9. `tts/minimax_tts_server.py`
10. `web/index.html`
11. `web/agent_control.html`

## 核心运行模型

### 1. 主服务

`app/main.py` 是主入口，负责：

- FastAPI API
- 静态页面托管
- Agent 生命周期
- ASR 生命周期
- PPT WebSocket 生命周期
- 与 TTS 服务交互

### 2. 状态机

`app/models.py` 里的 `AppMode` 很关键：

- `IDLE`
- `PRESENTING`
- `INTERRUPTED_QA`
- `WAITING_RESUME`
- `DEFENSE_QA`

很多“看起来像 bug”的行为其实是在维护这个状态机。

### 3. Presenter

`app/ppt_runtime.py` 里的 `Presenter` 负责：

- 加载当前页讲稿
- 切分讲稿
- 按 segment 播放
- 自动翻到下一页
- 记录 resume point

如果你改了这里，最容易破坏“中断后恢复”和“自动翻页”的一致性。

### 4. ToolRegistry

`app/tools.py` 定义了 Agent 实际可调用的控制工具，例如：

- `presentation_start`
- `presentation_pause`
- `presentation_resume`
- `presentation_replay_page`
- `presentation_jump_and_hold`
- `presentation_jump_for_qa`
- `presentation_enter_defense_qa`
- `presentation_finish`
- `ppt_navigate`

Agent 的很多行为不是直接写在 prompt 里，而是通过这些 tool 落地。

### 5. AgentRuntime

`app/agent_runtime.py` 用 `deepagents + langchain_openai + langgraph` 创建 Agent。

它不是一个纯文本聊天接口，而是一个会调用工具的编排 Agent。

## 前后端耦合点

这个项目有几个关键耦合，不理解很容易误改：

- `web/index.html` 会通过 WebSocket 接收翻页和状态同步指令
- 页面切换后会把 `speaker-notes` 和当前页文本回传给后端
- 后端依赖这些回传内容来判断当前页和播放内容
- `web/agent_control.html` 默认直接调用主服务 API

所以：

- 不要随便改页面上的 `speaker-notes` 约定
- 不要轻易改变 `/ppt/page_enter` 的入参结构
- 不要无意中打断 `/runtime/status`、`/asr/events`、`/chat` 这些接口

## 配置规则

所有运行配置统一来自根目录 `.env`。

重点：

- 不要把真实 key 写回代码
- 不要新增“只有你自己知道”的隐藏配置来源
- 如果新增配置项，请同步更新：
  - `.env.example`
  - `README.md`
  - 必要时更新 `important_to_agent.md`

## 当前外部依赖

- OpenAI 兼容 LLM API
- MiniMax TTS WebSocket API
- 本地音频输入设备
- 本地音频输出设备
- `faster-whisper`

这意味着很多问题不一定是代码 bug，也可能是环境问题。

## 修改时优先保护的行为

如果你要重构，优先保证这些行为不回归：

1. 演讲时可被打断进入 QA
2. QA 后可从断点继续
3. 最后一页后锁定到 `DEFENSE_QA`
4. 页面跳转后讲稿与当前页一致
5. TTS 停止/恢复不会串音
6. ASR 事件流还能持续输出

## 高风险区域

这些地方改动要特别小心：

- `Presenter._run`
- `ToolRegistry` 中所有会切换 mode 的工具
- `ppt_page_enter`
- `/chat` 的 SSE 流处理
- `tts/minimax_tts_server.py` 的 stop / preload / queue 逻辑

## 如果用户让你“顺手优化”

先别急着大改。这个仓库目前更需要：

- 稳定性
- 明确配置
- 易部署
- 行为可预期

通常比“架构美化”更重要。

## 推荐的改动习惯

- 先检查 `AppMode` 是否受影响
- 先看是否会破坏 resume point
- 涉及配置时同步更新 `.env.example`
- 涉及用户使用方式时同步更新 `README.md`
- 涉及项目全局理解时同步更新本文件

## 对不会写代码的维护者意味着什么

开源后很可能有人只会这样工作：

- 打开仓库
- 让 Codex 读取 `README.md`
- 让 Codex 读取 `important_to_agent.md`
- 直接要求 Codex 修改功能

所以你写的改动应当：

- 结构清晰
- 配置集中
- 命名直白
- 尽量减少“隐式知识”
