"""run_tool_subprocess 流式日志模式测试（fd 直通：子进程边跑边落盘）。

stream_log=True 三态：正常（输出+stderr 合并落盘、不回读）/ 超时杀树返回
None / append+prefix 续写；对照模式（capture 后一次性落盘）原行为回归。
子进程用 sys.executable 内联脚本，全离线。
"""

import sys
import time

from aite.tools.subproc import run_tool_subprocess


class TestStreamLog:
    def test_success_streams_output_to_log(self, tmp_path):
        log = tmp_path / "logs" / "s1.log"
        args = [sys.executable, "-c",
                "import sys; print('hello-stream'); print('err-line', file=sys.stderr)"]
        rc, out, err = run_tool_subprocess(args, log_path=log, timeout=60,
                                           log_prefix="[aite] start\n",
                                           stream_log=True)
        assert rc == 0 and out == "" and err == ""   # 流式模式不回读输出
        text = log.read_text(encoding="utf-8")
        assert text.startswith("[aite] start\n")     # prefix 先落盘（flush 早于子进程输出）
        assert "hello-stream" in text
        assert "err-line" in text                    # stderr 合并进同一文件

    def test_timeout_kills_and_returns_none(self, tmp_path):
        log = tmp_path / "s1.log"
        # -u：子进程 stdout 不块缓冲，杀树前已 print 的行确实落盘（否则缓冲
        # 未满 8KB 被杀即丢——测的是流式落盘机制，不是 Python 缓冲语义）
        args = [sys.executable, "-u", "-c",
                "print('partial'); import time; time.sleep(30)"]
        t0 = time.monotonic()
        rc, out, err = run_tool_subprocess(args, log_path=log, timeout=2,
                                           stream_log=True)
        elapsed = time.monotonic() - t0
        assert rc is None and out == "" and err == ""
        assert elapsed < 20                          # 杀树即返回，不悬挂
        assert "partial" in log.read_text(encoding="utf-8")   # 已产出输出已落盘

    def test_append_mode_keeps_previous_content(self, tmp_path):
        log = tmp_path / "s1.log"
        log.write_text("OLD\n", encoding="utf-8")
        rc, _, _ = run_tool_subprocess([sys.executable, "-c", "print('NEW')"],
                                       log_path=log, timeout=60,
                                       append_log=True, stream_log=True)
        assert rc == 0
        text = log.read_text(encoding="utf-8")
        assert "OLD" in text and "NEW" in text


class TestCaptureModeRegression:
    def test_capture_returns_out_err(self, tmp_path):
        """缺省（非流式）行为不变：capture 后一次性落盘并回传输出。"""
        log = tmp_path / "s1.log"
        rc, out, err = run_tool_subprocess(
            [sys.executable, "-c",
             "import sys; print('o'); print('e', file=sys.stderr)"],
            log_path=log, timeout=60, log_prefix="P|")
        assert rc == 0 and "o" in out and "e" in err
        text = log.read_text(encoding="utf-8")
        assert text.startswith("P|") and "o" in text and "e" in text
