"""Minimal slcan driver (stdlib only)."""
import os, termios, tty, time, select

class Slcan:
    def __init__(self, port="/dev/cu.usbmodem31101", speed=6, silent=False):
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        tty.setraw(self.fd, termios.TCSANOW)
        self.buf = b""; self.other = []
        self.cmd("C"); time.sleep(.05); self.drain()
        self.cmd("V"); time.sleep(.1); self.version = self.drain()
        self.cmd("S%d" % speed); self.cmd("M1" if silent else "M0"); self.cmd("O")
        time.sleep(.05)
        self.open_reply = self.drain() if False else b""
    def cmd(self, s):
        data = s.encode() + b"\r"
        while data:
            select.select([], [self.fd], [], 1)
            data = data[os.write(self.fd, data):]
    def drain(self):
        out = b""
        while select.select([self.fd], [], [], .02)[0]:
            d = os.read(self.fd, 4096)
            if not d: break
            out += d
        return out
    def send(self, cid, data, ext=None):
        ext = cid > 0x7FF if ext is None else ext
        self.cmd(("T%08X" if ext else "t%03X") % cid + "%d" % len(data) + bytes(data).hex().upper())
    def recv(self, timeout):
        end = time.monotonic() + timeout
        while True:
            while True:
                i = min([x for x in (self.buf.find(b"\r"), self.buf.find(b"\a")) if x >= 0], default=-1)
                if i < 0: break
                line, self.buf = self.buf[:i], self.buf[i+1:]
                f = self.parse(line.decode("latin1"))
                if f: return f
                if line: self.other.append(line)
            left = end - time.monotonic()
            if left <= 0: return None
            if select.select([self.fd], [], [], left)[0]:
                self.buf += os.read(self.fd, 4096)
    @staticmethod
    def parse(l):
        try:
            if l[0] == "t": n = 3
            elif l[0] == "T": n = 8
            else: return None
            cid = int(l[1:1+n], 16); dlc = int(l[1+n], 16)
            return cid, bytes.fromhex(l[2+n:2+n+2*dlc]), l[0] == "T"
        except (IndexError, ValueError): return None
    def close(self):
        try: self.cmd("C"); time.sleep(.05)
        finally: os.close(self.fd)
