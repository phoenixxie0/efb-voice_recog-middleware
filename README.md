# VoiceRecogMiddleware（SiliconFlow 硅基流动版）

EFB（EH Forwarder Bot）中间件：把收到的**语音消息**自动转成文字，并把文字**编辑进原语音消息**。
本分支已从原版（Baidu / Azure / 讯飞 / 腾讯）**精简改造**为仅使用 **硅基流动(SiliconFlow)** 的语音转写接口。

- 中间件 ID：`phoenix.voice_recog`
- 运行依赖：Python >= 3.6、`ehforwarderbot`、`requests`；处理 `amr` 等非常见音频格式时需要 `pydub` + 系统 `ffmpeg`

## 安装

```bash
pip install "git+https://github.com/phoenixxie0/efb-voice_recog-middleware.git"
```

## 启用

在 EFB 主配置 `config.yaml` 的 `middlewares:` 中加入：

```yaml
middlewares:
  - phoenix.voice_recog
```

## 配置

配置文件路径（按中间件 ID 自动生成）：

- Linux / macOS：`$HOME/.ehforwarderbot/profiles/default/phoenix.voice_recog/config.yaml`
- Windows：`%USERPROFILE%\.ehforwarderbot\profiles\default\phoenix.voice_recog\config.yaml`

示例：

```yaml
# 是否自动识别收到的语音消息（true=自动；false=仅在 Master 端回复语音并发送 recog` 时识别）
auto: true

speech_api:
  siliconflow:
    # 必填：硅基流动 API Key（在 https://cloud.siliconflow.cn 获取）
    api_key: "sk-你的Key"

    # 语音识别模型；默认 FunAudioLLM/SenseVoiceSmall（免费，需账号实名）
    # 可按需改成其它模型（以平台当前可用为准，部分模型免费）
    model: "FunAudioLLM/SenseVoiceSmall"

    # 仅用于消息前缀里显示的语种标签，接口本身会自动识别语言
    lang: "zh"

    # 可选：接口地址（一般无需修改）
    endpoint: "https://api.siliconflow.cn/v1/audio/transcriptions"

    # 可选：强制把音频转成 16k 单声道 wav 再上传（处理 amr 等格式时用；需 ffmpeg）
    force_wav: false

    # 可选：请求超时（秒）
    timeout: 120
```

### 常用模型

- `FunAudioLLM/SenseVoiceSmall`：**默认**，中文/多语种，免费（需实名）。
- `TeleAI/TeleSpeechASR`：电话/通用语音转写。
- 其它（如 `Qwen/Qwen3-ASR-*` 等）以硅基流动控制台“模型”页为准；把 `model` 改成对应 ID 即可。

## 使用

- `auto: true`：收到语音消息即自动识别，并把文字附到该语音消息上。
- 也可在 Master（如 Telegram）端**回复某条语音**并发送 `recog\`` 触发识别。

## 消息样式

识别结果样式为：`siliconflow(zh): 识别结果`

## 多模型共识 + GSR 润色（可选）

除单模型 `siliconflow` 外，另有 `siliconflow_multi`：**多个转写模型共识**得到忠实文本，并可选开启 **GSR（生成式/语义优化）优先**输出更自然可读的文本。启用它时**不要**同时启用 `siliconflow`（否则会有两条结果）。

```yaml
speech_api:
  siliconflow_multi:
    api_key: "sk-你的Key"
    lang: "zh"
    # 保真共识用的“纯转写”模型（建议跨厂商组合）
    models_transcribe:
      - "FunAudioLLM/SenseVoiceSmall"       # 免费
      - "XingChenAGI/XingChenASR-V3.2"
      - "Qwen/Qwen3-ASR-1.7B"
    short_threshold_sec: 10   # 音频 <= 10s 视为短语音 → 取众数；否则长语音 → 取相似度中心(medoid)
    short_threshold_chars: 20 # 拿不到时长时用文本字数兜底
    timeout: 180
    fallback_model: "FunAudioLLM/SenseVoiceSmall"
    show_both: false          # true：同时输出“忠实 / 润色(GSR)”两版
    gsr:
      enable: false           # 默认关；打开则 GSR 作为主输出(最高优先级)
      model: "XingChenAGI/XingChenGSR-V1.0"
      only_when: "long"       # any | long | short —— 何时启用 GSR（建议 long）
      timeout: 120
```

行为：
- `gsr.enable=false`（默认）：只做保真共识，短语音众数 / 长语音 medoid，输出忠实文本，延迟最低。
- `gsr.enable=true`：GSR 优先，直接取 GSR 的润色文本；GSR 失败/超时则回退到保真共识。
  - `only_when=long`：短语音仍走快速众数，只有长对话才用 GSR 润色（推荐）。
- 说明：GSR 是“生成式语义优化”，会**改写**文本（更通顺但可能偏离原话），属可选可读版；桥接需保真时请保持关闭。

## 调试日志（可选）

在对应引擎配置下加 `debug: true`，即会在**配置目录**（与 `config.yaml` 同目录）追加写日志文件（默认 `debug.log`），记录转换全过程：

- 每个引擎/模型**识别到了什么**（含错误信息）；
- 共识**对比过程**：短语音的众数统计、长语音的 medoid 平均相似度打分、最终忠实文本；
- **GSR** 是否启用、模式(short/long)、是否并行/补跑、GSR 文本、以及最终是否采用（含原因）。

```yaml
speech_api:
  siliconflow_multi:
    api_key: "sk-..."
    debug: true                # 开启调试日志
    debug_log_name: debug.log  # 可选
    # ... 其它配置同上
```
单模型 `siliconflow` 也支持同样两个键。日志文件路径示例：
`~/.ehforwarderbot/profiles/default/phoenix.voice_recog/debug.log`（Windows：`%USERPROFILE%\.ehforwarderbot\profiles\default\phoenix.voice_recog\debug.log`）。

## 编辑延迟（避免 "edit but does not exist in database" 竞态）

语音识别很快（如硅基 ASR 0.4s）时，“把文本编辑进原语音消息”可能早于原始语音入库，导致 telegram master 回退成“另发一条新消息”。可在配置**顶层**（与 `auto` 同级）加：

```yaml
edit_delay: 1.0          # 发送编辑前的等待秒数（默认 1.0）
edit_wait_timeout: 2.0   # 等待原消息入库的最长时间（默认 2.0）
```

中间件会在发送编辑前先短暂等待，并尽量轮询确认原消息已在 master 数据库中，从而把识别文本编辑进原语音消息、避免该提示。

## 是否显示引擎前缀

默认**只显示识别文本**（单引擎时更干净）。若想恢复“引擎名(lang): 文本”的前缀（多引擎对比时有用），在配置**顶层**加：

```yaml
show_engine_label: false   # 默认 false：只显示转写文本；true：显示 "siliconflow(zh): 文本"
```

## 许可

AGPLv3+
