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

## 许可

AGPLv3+
