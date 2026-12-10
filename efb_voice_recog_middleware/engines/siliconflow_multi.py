# coding: utf-8
"""硅基流动 多模型引擎：保真共识 + 可选 GSR 优先润色 + 调试日志。

- models_transcribe：纯转写模型组合，短音频取“众数”、长音频取“相似度中心(medoid)”，得到忠实文本。
- gsr：生成式(语义优化)模型，作为可选开关；开启后作为**主输出(最高优先级)**，失败则回退保真共识。

配置示例（config.yaml 的 speech_api.siliconflow_multi）：
    api_key: "sk-....."
    lang: "zh"
    models_transcribe:
      - "FunAudioLLM/SenseVoiceSmall"
      - "XingChenAGI/XingChenASR-V3.2"
      - "Qwen/Qwen3-ASR-1.7B"
    short_threshold_sec: 10
    short_threshold_chars: 20
    timeout: 180
    fallback_model: "FunAudioLLM/SenseVoiceSmall"
    gsr:
      enable: false
      model: "XingChenAGI/XingChenGSR-V1.0"
      only_when: "long"        # any | long | short
      timeout: 120
    show_both: false
    debug: false               # true：在配置目录写 debug.log，记录各模型结果/对比过程/GSR 决定
    debug_log_name: debug.log
"""
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import SpeechEngine
from .siliconflow import SiliconFlowSpeech
from ._consensus import choose, normalize, similarity
from ._debug import make_debug


class SiliconFlowMultiSpeech(SpeechEngine):
    engine_name = "siliconflow"
    lang_list = ["zh", "en", "auto"]

    def __init__(self, cfg: dict):
        cfg = cfg or {}
        self.api_key = cfg.get("api_key") or cfg.get("apiKey")
        if not self.api_key:
            raise ValueError("siliconflow_multi 缺少 api_key（请在 speech_api.siliconflow_multi.api_key 填写）")
        self.endpoint = cfg.get("endpoint", "https://api.siliconflow.cn/v1/audio/transcriptions")
        self.lang = cfg.get("lang", "zh")
        self.short_sec = float(cfg.get("short_threshold_sec", 10))
        self.short_chars = int(cfg.get("short_threshold_chars", 20))
        self.timeout = int(cfg.get("timeout", 180))
        self.models = list(cfg.get("models_transcribe") or ["FunAudioLLM/SenseVoiceSmall"])
        self.fallback_model = cfg.get("fallback_model", self.models[0] if self.models else "FunAudioLLM/SenseVoiceSmall")

        gsr = cfg.get("gsr") or {}
        self.gsr_enable = bool(gsr.get("enable", False))
        self.gsr_model = gsr.get("model", "XingChenAGI/XingChenGSR-V1.0")
        self.gsr_only_when = str(gsr.get("only_when", "long")).lower()
        self.gsr_timeout = int(gsr.get("timeout", 120))
        self.show_both = bool(cfg.get("show_both", False))

        self.debug = make_debug(cfg)
        self._engines = [SiliconFlowSpeech({
            "api_key": self.api_key, "model": m, "endpoint": self.endpoint,
            "lang": self.lang, "timeout": self.timeout}) for m in self.models]

    @staticmethod
    def _local_duration(file):
        try:
            import pydub
            return float(pydub.AudioSegment.from_file(file).duration_seconds)
        except Exception:
            return None

    def _run(self, engine, file):
        try:
            out = engine.recognize(file)
            return (getattr(engine, "model", "?"), (out[0] if out else ""), None)
        except Exception as e:
            return (getattr(engine, "model", "?"), None, repr(e))

    def _want_gsr(self, mode):
        if not self.gsr_enable:
            return False
        if self.gsr_only_when == "any":
            return True
        if self.gsr_only_when == "long":
            return mode == "long"
        if self.gsr_only_when == "short":
            return mode == "short"
        return mode == "long"

    def recognize(self, file, lang=""):
        dbg = self.debug
        dur = self._local_duration(file)
        mode = None
        if dur is not None:
            mode = "short" if dur <= self.short_sec else "long"
        dbg("[MULTI] 开始: 文件=%s 本地时长=%s 时长模式=%s 转写模型=%s | gsr.enable=%s only_when=%s"
            % (os.path.basename(str(file)), dur, mode, self.models, self.gsr_enable, self.gsr_only_when))

        if mode is not None:
            run_gsr_now = self._want_gsr(mode)
        else:
            run_gsr_now = self.gsr_enable and self.gsr_only_when == "any"
        gsr_engine = SiliconFlowSpeech({
            "api_key": self.api_key, "model": self.gsr_model, "endpoint": self.endpoint,
            "lang": self.lang, "timeout": self.gsr_timeout}) if run_gsr_now else None
        dbg("[MULTI] 本轮是否并行跑GSR: %s" % bool(gsr_engine))

        tasks = list(self._engines) + ([gsr_engine] if gsr_engine else [])
        with ThreadPoolExecutor(max_workers=max(1, len(tasks))) as ex:
            results = list(ex.map(lambda e: self._run(e, file), tasks))

        trans, gsr_text = [], None
        for eng, (name, txt, err) in zip(tasks, results):
            if eng is gsr_engine:
                if txt:
                    gsr_text = txt
                dbg("[MULTI] GSR模型 %s -> %r%s" % (name, txt, ("  错误:" + err) if err else ""))
            else:
                if txt:
                    trans.append((name, txt))
                dbg("[MULTI] 转写模型 %s -> %r%s" % (name, txt, ("  错误:" + err) if err else ""))

        if mode is None:
            maxlen = max([len(t) for _, t in trans], default=0)
            mode = "short" if maxlen <= self.short_chars else "long"
            dbg("[MULTI] 时长未知，按文本长度判定模式=%s (最长%d字)" % (mode, maxlen))

        faithful = choose([t for _, t in trans], short=(mode == "short"))
        try:
            raw_texts = [t for _, t in trans]
            if mode == "short":
                cnt = Counter(normalize(t) for t in raw_texts)
                dbg("[MULTI] 短语音众数统计(归一化): %s" % dict(cnt))
            else:
                for i, (nm, t) in enumerate(trans):
                    ti = normalize(t)
                    sims = [similarity(ti, normalize(u)) for j, (nm2, u) in enumerate(trans) if j != i]
                    avg = sum(sims) / len(sims) if sims else 0.0
                    dbg("[MULTI] medoid打分 %s 平均相似度=%.3f" % (nm, avg))
        except Exception:
            pass
        dbg("[MULTI] 保真共识结果= %r" % faithful)

        if gsr_text is None and not run_gsr_now and self._want_gsr(mode):
            try:
                ge = SiliconFlowSpeech({
                    "api_key": self.api_key, "model": self.gsr_model, "endpoint": self.endpoint,
                    "lang": self.lang, "timeout": self.gsr_timeout})
                out = ge.recognize(file)
                gsr_text = out[0] if out else None
                dbg("[MULTI] 补跑GSR(%s) -> %r" % (self.gsr_model, gsr_text))
            except Exception as e:
                gsr_text = None
                dbg("[MULTI] 补跑GSR失败: %r" % e)

        use_gsr = self._want_gsr(mode) and bool(gsr_text)
        dbg("[MULTI] GSR采用=%s (enable=%s only_when=%s mode=%s gsr_text空=%s)"
            % (use_gsr, self.gsr_enable, self.gsr_only_when, mode, not bool(gsr_text)))

        if use_gsr:
            if self.show_both and faithful:
                res = ["忠实: %s\n润色(GSR): %s" % (faithful, gsr_text)]
            else:
                res = [gsr_text]
        elif faithful:
            res = [faithful]
        elif gsr_text:
            res = [gsr_text]
        else:
            res = ["[语音识别失败]"]
        dbg("[MULTI] 最终返回= %r" % res)
        return res
