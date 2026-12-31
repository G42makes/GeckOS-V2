"""Small client for the mesen2-mcp server, used by run_tests.py from WSL."""

import json
import os
import queue
import subprocess
import threading

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SAVES = os.path.join(ROOT, ".tools", "mesen2-mcp", "Saves")
HOST = os.path.join(ROOT, ".tools", "mesen2-mcp", "MesenMcpHost.exe")


class MesenError(Exception):
    pass


def winpath(path):
    """The emulator is a Windows program and needs Windows paths."""
    out = subprocess.run(["wslpath", "-w", path], check=True, capture_output=True, text=True)
    return out.stdout.strip()


class Mesen:
    def __init__(self, results_dir):
        if not os.path.exists(HOST):
            raise MesenError(f"{HOST} not found; run arch/nes/tools/setup.sh first")
        os.makedirs(results_dir, exist_ok=True)
        self._stderr = []
        self._messages = queue.Queue()
        self._id = 0
        self._proc = subprocess.Popen(
            [HOST, "--mcp-results-dir=" + winpath(results_dir)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        try:
            self._request("initialize", {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "geckos-nes-tests", "version": "1"}}, timeout=60)
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        except BaseException:
            self._proc.kill()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._proc.poll() is None:
            try:
                self.call("stop", exitCode=0)
                self._proc.wait(timeout=15)
            except (MesenError, OSError, subprocess.TimeoutExpired):
                self._proc.kill()
                self._proc.wait()

    def tools(self):
        return self._request("tools/list", {})["tools"]

    def call(self, tool, timeout=60, **args):
        """Calls a tool and returns its decoded JSON result."""
        result = self._request("tools/call", {"name": tool, "arguments": args}, timeout)
        text = "".join(c.get("text", "") for c in result["content"])
        if result.get("isError"):
            raise MesenError(f"{tool}: {text}")
        try:
            return json.loads(text)
        except ValueError:
            return text

    # --- JSON-RPC with Content-Length framing

    def _send(self, payload):
        body = json.dumps(payload).encode("utf-8")
        self._proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        self._proc.stdin.flush()

    def _request(self, method, params, timeout=60):
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        while True:
            try:
                msg = self._messages.get(timeout=timeout)
            except queue.Empty:
                raise MesenError(f"no answer to {method} within {timeout} s") from None
            if msg is None:
                raise MesenError("the emulator exited unexpectedly:\n" + "".join(self._stderr[-20:]))
            if msg.get("id") != self._id:
                continue    # notification, or the answer to a request that timed out
            if "error" in msg:
                raise MesenError(f"{method}: {msg['error']}")
            return msg["result"]

    def _read_stdout(self):
        stream = self._proc.stdout
        while True:
            length = 0
            while True:
                line = stream.readline()
                if not line:
                    self._messages.put(None)
                    return
                if line in (b"\r\n", b"\n"):
                    break
                key, _, value = line.decode("ascii", "replace").partition(":")
                if key.strip().lower() == "content-length":
                    length = int(value)
            if length:
                self._messages.put(json.loads(stream.read(length)))

    def _read_stderr(self):
        for line in self._proc.stderr:
            self._stderr.append(line.decode("utf-8", "replace"))
