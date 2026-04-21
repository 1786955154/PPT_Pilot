# PPT-Pilot 详细使用手册（Windows）

本文档面向首次使用 `PPT-Pilot` 的用户，覆盖从克隆、部署、配置到实际汇报操作的完整流程。

- 项目仓库：`https://github.com/ssocean/PPT_Pilot`
- 适用系统：Windows
- 适用 Python：3.11（推荐）
- 文档更新日期：2026-04-18

## 1. 项目能力概览

`PPT-Pilot` 是一个“汇报流程编排型 Agent”，不是普通聊天机器人。它可以协同完成以下动作：

1. 在网页中播放和翻页 PPT（HTML 版页面）。
2. 读取当前页讲稿（`speaker-notes`）。
3. 根据状态机自动汇报、被打断、问答、继续汇报。
4. 通过本地 ASR（语音识别）和 MiniMax TTS（语音合成）进行语音交互。

### 2026-04 新增：内容工作区（上传即开讲）

现在支持在 `agent_control.html` 的「配置中心」中：

1. 新建项目工作区。
2. 上传 `.pptx` + 辅助资料（`md/txt/pdf/docx/xlsx`）。
3. 自动生成页面与 `speaker-notes`。
4. 逐页确认讲稿后再开讲（未确认会被门禁阻止）。

## 2. 克隆代码

### 2.1 标准克隆（优先）

```powershell
git clone https://github.com/ssocean/PPT_Pilot.git
cd PPT_Pilot
```

### 2.2 如果 GitHub 网络不稳定（可选镜像）

```powershell
git clone https://gitclone.com/github.com/ssocean/PPT_Pilot.git
cd PPT_Pilot
```

## 3. 创建运行环境

项目 README 推荐使用 conda；如果你没有 conda，可使用 venv（效果等价）。

### 3.1 conda 方案（官方推荐）

```powershell
conda create -n pptpilot python=3.11 -y
conda activate pptpilot
pip install -r requirements.txt
```

### 3.2 venv 方案（无 conda 时推荐）

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\pip install -r requirements.txt
```

## 4. 配置 `.env`

### 4.1 初始化配置文件

```powershell
Copy-Item .env.example .env
```

### 4.2 必填与建议项

完整可用至少需要两类密钥：

1. `OPENAI_API_KEY`：用于 LLM 推理。
2. `MINIMAX_API_KEY`：用于 TTS 语音播报。

建议同时确认下列字段：

- `OPENAI_BASE_URL`（如果你使用兼容 OpenAI 的代理地址）
- `OPENAI_MODEL`（建议至少中档模型）
- `MINIMAX_WS_URL`、`MINIMAX_MODEL`、`MINIMAX_VOICE_ID`

建议将 `MINIMAX_WS_URL` 设置为：

```env
MINIMAX_WS_URL=wss://api.minimax.chat/ws/v1/t2a_v2
```

如果你使用“高保真原图 + 自动讲稿”导入流程，建议同时保留以下默认项：

```env
CONTENT_NOTES_USE_LLM=1
CONTENT_NOTES_MAX_CHARS=220
CONTENT_IMPORT_LLM_TIMEOUT_SECONDS=22
CONTENT_FIDELITY_USE_NATIVE_IMAGE=1
```

### 4.3 ASR 设备参数（非常关键）

默认示例配置是 GPU 模式：

```env
ASR_DEVICE=cuda
ASR_COMPUTE_TYPE=float16
```

如果你的机器没有可用 CUDA 驱动，请改成 CPU 模式：

```env
ASR_DEVICE=cpu
ASR_COMPUTE_TYPE=int8
```

否则主服务在启动时会报错：`CUDA driver version is insufficient for CUDA runtime version`。

## 5. 启动项目

在仓库根目录执行：

```powershell
python run.py
```

如果你使用 venv：

```powershell
.\.venv\Scripts\python run.py
```

该命令会同时拉起两个服务：

1. TTS 服务：`127.0.0.1:15000`
2. 主服务：`127.0.0.1:15005`

## 6. 部署验证（建议首启必做）

### 6.1 浏览器入口

- 汇报页：`http://127.0.0.1:15005/web/`
- 控制台：`http://127.0.0.1:15005/web/agent_control.html`

### 6.2 API 健康检查（PowerShell）

```powershell
Invoke-RestMethod http://127.0.0.1:15005/runtime/status | ConvertTo-Json -Depth 8
Invoke-RestMethod http://127.0.0.1:15005/ppt/pages | ConvertTo-Json -Depth 8
Invoke-RestMethod http://127.0.0.1:15005/runtime/env/status | ConvertTo-Json -Depth 8
Invoke-RestMethod http://127.0.0.1:15000/status | ConvertTo-Json -Depth 8
```

正常情况下你应看到：

- `runtime/status` 能返回 `presentation/asr/tts/agent` 结构。
- `ppt/pages` 能识别到页面列表（示例仓库通常是 1~15）。
- `runtime/env/status` 会显示是否已填 OpenAI / MiniMax Key。

## 7. 实际使用流程（推荐顺序）

### 7.1 打开两个页面

1. 打开 `web/`：负责展示 PPT 页面，并向后端上报当前页讲稿。
2. 打开 `agent_control.html`：负责语音输入、发指令、状态观察。

注意：如果只开控制台不打开 `web/`，后端会没有 PPT WebSocket 客户端，翻页控制无法生效。

### 7.2 首次配置弹窗

当系统检测到缺少 `OPENAI_API_KEY` 或 `MINIMAX_API_KEY` 时，控制台会弹窗要求填写。

- 保存后会写回 `.env`
- 需要重启服务才生效

如果你要导入自己的汇报内容，请先在控制台中打开「配置中心」，再进入：

1. `内容工作区`：新建项目、上传 `.pptx` 和辅助资料、发起导入
2. `讲稿预览确认`：逐页检查并确认 `speaker-notes`

### 7.3 选择麦克风

在控制台中的“语音输入设备”下拉框中选择输入设备：

- 推荐选择稳定的物理麦克风或会议回采设备
- 可先用 `/asr/devices` 检查设备是否可见

### 7.4 两种语音输入模式

1. 连续自动监听：打开开关后，识别结果会持续追加到输入框。
2. 按住说话（PTT）：按住按钮或键盘空格，松开发送到 Agent。

快捷键：

- `空格`：按住说话，松开发送（输入框聚焦时不会触发）
- `Ctrl+Enter`：发送文本指令

### 7.5 汇报控制按钮

1. `开始汇报`：触发 `/presentation/start`
2. `继续汇报`：触发 `/presentation/resume`
3. `停止输出`：触发 `/stop`
4. `进入答辩模式`：触发 `/presentation/enter-defense-qa`

### 7.6 建议操作节奏

1. 先点击“开始汇报”。
2. 评委提问时用“按住说话”或文本输入发问。
3. 回答后如需继续，点击“继续汇报”。
4. 汇报结束后点击“进入答辩模式”。

## 8. 常用自然语言指令示例

你可以直接在文本框或语音中说：

- `你可以开始了`
- `继续吧`
- `跳到第 6 页`
- `解释一下这里的实验设置`
- `讲讲你的方法怎么实现的`

## 9. 如何替换成你自己的汇报内容

如果你要改成自己的答辩内容，至少要同步修改以下位置：

1. `app/agent_runtime.py`：系统提示词中的章节结构与跳转规则。
2. `skills/paper-knowledge/`：知识底座内容。
3. `web/pages/*.html`：页面可视内容。
4. 每页 `speaker-notes`：实际播报讲稿来源。

重点：只改可视文字不改 `speaker-notes`，会导致“页面是新内容，但播报还是旧稿子”。

## 10. 关键 API 速查

- `GET /runtime/status`：整体运行状态
- `GET /runtime/config`：公开运行配置
- `GET /runtime/env/status`：是否填了关键密钥
- `POST /runtime/env/update`：更新 `.env` 的部分配置
- `GET /asr/devices`：麦克风列表
- `POST /asr/start`：启动 ASR
- `POST /asr/stop`：停止 ASR
- `GET /asr/events`：ASR 事件流
- `POST /presentation/start`：开始汇报
- `POST /presentation/resume`：继续汇报
- `POST /presentation/enter-defense-qa`：进入答辩模式
- `POST /chat`：Agent 对话流
- `POST /stop`：停止当前输出

## 11. 常见问题排查

### 11.1 启动时报 CUDA 错误

现象：`CUDA driver version is insufficient for CUDA runtime version`

处理：在 `.env` 中改为

```env
ASR_DEVICE=cpu
ASR_COMPUTE_TYPE=int8
```

### 11.2 `/chat` 返回 401

现象：`You didn't provide an API key`

处理：补齐 `.env` 的 `OPENAI_API_KEY`（以及正确的 `OPENAI_BASE_URL`）。

### 11.3 TTS 返回 500

现象：`MINIMAX_API_KEY is not set`

处理：补齐 `.env` 的 `MINIMAX_API_KEY`。

### 11.4 看得到页面但无法联动翻页

检查：是否打开了 `http://127.0.0.1:15005/web/` 页面；否则后端没有 WS 客户端。

### 11.5 没有识别到麦克风

处理建议：

1. 用 `GET /asr/devices` 查看设备是否可见。
2. 在系统声音设置里确认设备未被独占。
3. 更换 hostapi 对应设备（MME/DirectSound/WASAPI 中常有重复设备）。

### 11.6 关闭服务时看到 `CancelledError`

按 `Ctrl+C` 停止时，`tts_server` 可能打印 `CancelledError` 栈。若最终显示 `Servers stopped.`，通常可视为已正常退出。

## 12. 停止与重启

### 12.1 停止服务

在启动终端按 `Ctrl+C`。

### 12.2 重启服务

修改 `.env` 后建议完整重启：

1. 先 `Ctrl+C` 停止。
2. 重新执行 `python run.py`。

## 13. 一次性检查清单

上线前可按以下清单快速确认：

1. Python 版本为 3.11。
2. `pip install -r requirements.txt` 无报错。
3. `.env` 已填 `OPENAI_API_KEY` 与 `MINIMAX_API_KEY`。
4. `ASR_DEVICE` 与机器硬件匹配（GPU 或 CPU）。
5. `15000` 与 `15005` 端口启动成功。
6. `web/` 和 `agent_control.html` 都可打开。
7. `runtime/status`、`asr/devices`、`chat` 均可正常返回。

---

如果你只想先做“无语音彩排”，可以先填 `OPENAI_API_KEY`，暂时不填 MiniMax Key；这样能走文本问答流程，但不会有完整 TTS 播报能力。
