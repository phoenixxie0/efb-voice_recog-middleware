# coding: utf-8
"""轻量调试日志：开启后在“配置目录”追加写日志文件，记录识别/对比过程。

配置目录由中间件通过 cfg['_config_dir'] 注入（即 config.yaml 所在目录）。
引擎配置里：
    debug: true                # 开启调试日志
    debug_log_name: debug.log  # 可选，日志文件名
"""
import os
import threading
import datetime


class DebugLog:
    def __init__(self, enabled, config_dir, filename="debug.log"):
        self.ok = False
        self.path = None
        if not enabled or not config_dir:
            return
        try:
            os.makedirs(config_dir, exist_ok=True)
            self.path = os.path.join(config_dir, filename)
            self._lock = threading.Lock()
            self.ok = True
        except Exception:
            self.ok = False

    def __call__(self, msg):
        if not self.ok:
            return
        try:
            ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            with self._lock:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write("[%s] %s\n" % (ts, msg))
                    f.flush()
        except Exception:
            pass


def make_debug(cfg):
    """根据引擎配置构造调试日志器；未开启则返回一个空操作对象。"""
    cfg = cfg or {}
    return DebugLog(bool(cfg.get("debug")), cfg.get("_config_dir"), cfg.get("debug_log_name", "debug.log"))
