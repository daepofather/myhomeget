"""비밀번호 잠금. 비밀번호는 저장하지 않고 scrypt 해시만 남긴다. 로그인 상태는 메모리에만 있다."""
import hashlib
import hmac
import json
import secrets
import threading
import time

HOURS = 12      # 로그인 유지 시간. 서버를 다시 켜면 그 전에도 잠긴다
TRIES = 5       # 연속으로 틀리면
WAIT = 60       # 이만큼(초) 기다려야 한다
MIN = 8
ALL, ALL_TRIES, ALL_WAIT = "*", 20, 600     # 바깥 접속은 주소를 바꿔 가며 틀려도 모두 합쳐 20번이면 10분 쉰다


class Denied(Exception):
    pass


def _hash(pw, salt):
    return hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()


class Auth:
    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        self.sessions, self.fails = {}, {}

    def ready(self):
        return self.path.exists()

    def _save(self, pw):
        if not isinstance(pw, str) or not MIN <= len(pw) <= 200:
            raise ValueError(f"비밀번호는 {MIN}자 이상으로 정해 주세요")
        salt = secrets.token_bytes(16)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"salt": salt.hex(), "hash": _hash(pw, salt)}), encoding="utf-8")
        tmp.replace(self.path)

    def _check(self, pw, who=""):
        """who 는 바깥에서 들어온 주소. 이 PC 에서 열었으면 빈 값이라 남이 바깥에서 틀려도 잠기지 않는다."""
        now = time.monotonic()
        if len(self.fails) > 500:
            self.fails = {k: v for k, v in self.fails.items() if v[1] > now or k in ("", ALL)}
        keys = [(who, TRIES, WAIT)] + ([(ALL, ALL_TRIES, ALL_WAIT)] if who else [])
        left = max(self.fails.get(k, (0, 0.0))[1] for k, _, _ in keys) - now
        if left > 0:
            raise Denied(f"여러 번 틀려 잠겼습니다. {int(left) + 1}초 뒤에 다시 해 주세요")
        a = json.loads(self.path.read_text(encoding="utf-8"))
        if hmac.compare_digest(_hash(str(pw)[:200], bytes.fromhex(a["salt"])), a["hash"]):
            self.fails.pop(who, None)
            return
        for k, tries, wait in keys:
            n = self.fails.get(k, (0, 0.0))[0] + 1
            self.fails[k] = (0, now + wait) if n >= tries else (n, 0.0)
        raise Denied("비밀번호가 맞지 않습니다")

    def _open(self):
        token = secrets.token_urlsafe(32)
        self.sessions[token] = time.monotonic() + HOURS * 3600
        return token

    def setup(self, pw):
        with self.lock:
            if self.ready():
                raise Denied("이미 비밀번호가 있습니다")
            self._save(pw)
            return self._open()

    def login(self, pw, who=""):
        with self.lock:
            if not self.ready():
                raise Denied("먼저 비밀번호를 정해 주세요")
            self._check(pw, who)
            return self._open()

    def change(self, old, new, who=""):
        """바꾸면 다른 창의 로그인은 모두 풀린다."""
        with self.lock:
            self._check(old, who)
            self._save(new)
            self.sessions.clear()
            return self._open()

    def valid(self, token):
        with self.lock:
            now = time.monotonic()
            self.sessions = {t: e for t, e in self.sessions.items() if e > now}
            return self.ready() and token in self.sessions

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)
