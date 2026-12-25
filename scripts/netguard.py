"""ハーネスの外部通信を通す関所(このPCの中だけで動く中継プロキシ)。

既定では全部拒否して記録する。allow_web=True のときだけ、公開サイトの閲覧を通す。
その場合も、開発元への送信・更新確認・クラウドAIと、家庭内の機器あては拒否する。
"""
import ipaddress
import json
import select
import socket
import socketserver
import threading
import time
from urllib.parse import urlsplit

# 調べものに不要で、ハーネスが自動で接続しうる先
BLOCKED = ("opencode.ai", "models.dev", "anoma.ly", "pi.dev", "npmjs.org", "npmjs.com", "posthog.com", "sentry.io",
           "honeycomb.io", "segment.io", "statsig.com", "datadoghq.com", "api.github.com", "githubcopilot.com",
           "openai.com", "anthropic.com", "openrouter.ai", "generativelanguage.googleapis.com", "aaif.io", "block.xyz")


def public_address(host, port):
    """名前を引き、公開アドレスのときだけ返す。家庭内やこのPCへの回り込みを防ぐ。"""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not infos or any(not ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos):
        raise PermissionError("公開アドレスではない")
    return infos[0][4]


class _Handler(socketserver.StreamRequestHandler):
    timeout = 60

    def handle(self):
        guard = self.server.guard
        try:
            line = self.rfile.readline(65536).decode("latin-1").split()
            if len(line) != 3:
                return
            method, target, version = line
            headers = []
            while (h := self.rfile.readline(65536)) not in (b"\r\n", b"\n", b""):
                headers.append(h)
            u = urlsplit("//" + target if method == "CONNECT" else target)
            host, port = (u.hostname or "").lower().rstrip("."), u.port or (443 if method == "CONNECT" else 80)
        except (ValueError, OSError):
            return
        why = guard.deny_reason(host, port)
        up = None
        if not why:
            try:
                addr = public_address(host, port)
                up = socket.create_connection(addr[:2], timeout=20)
            except (OSError, PermissionError) as e:
                why = str(e) or type(e).__name__
        guard.record(host, port, method, why)
        if why:
            self.wfile.write(b"HTTP/1.1 403 Blocked by netguard\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return
        with up:
            if method == "CONNECT":
                self.wfile.write(b"HTTP/1.1 200 OK\r\n\r\n")
            else:   # 接続を使い回すと別の宛先を混ぜられるので、1回ごとに切る
                path = (u.path or "/") + (f"?{u.query}" if u.query else "")
                keep = [h for h in headers if not h.lower().startswith((b"connection:", b"proxy-"))]
                up.sendall(f"{method} {path} {version}\r\n".encode("latin-1") + b"".join(keep) + b"Connection: close\r\n\r\n")
            self._pipe(up)

    def _pipe(self, up):
        # rfile が先読みした分を取りこぼさない
        self.connection.setblocking(False)
        try:
            early = self.rfile.peek()
        except OSError:
            early = b""
        self.connection.setblocking(True)
        try:
            if early:
                up.sendall(early)
            while True:
                ready, _, _ = select.select([self.connection, up], [], [], 300)
                if not ready:
                    return
                for s in ready:
                    data = s.recv(65536)
                    if not data:
                        return
                    (up if s is self.connection else self.connection).sendall(data)
        except OSError:
            return


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


class NetGuard:
    def __init__(self, log_path=None, allow_web=False):
        self.allow_web, self.log_path, self.events = allow_web, log_path, []
        self._lock = threading.Lock()
        self._srv = _Server(("127.0.0.1", 0), _Handler)
        self._srv.guard = self
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}"

    def deny_reason(self, host, port):
        if not self.allow_web:
            return "外部通信は禁止"
        if port not in (80, 443):
            return "80/443 以外のポート"
        if any(host == b or host.endswith("." + b) for b in BLOCKED):
            return "不要な送信先"
        return None

    def record(self, host, port, method, why):
        e = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "host": host, "port": port, "method": method,
             "result": "拒否: " + why if why else "許可"}
        with self._lock:
            self.events.append(e)
            if self.log_path:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")

    def hosts(self, allowed):
        return sorted({e["host"] for e in self.events if (e["result"] == "許可") == allowed})

    def __enter__(self):
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self._srv.shutdown()
        self._srv.server_close()
