"""A tiny SMTP sink for tests: accepts any message (no TLS, no auth) and keeps it in `messages`. Standard library only.
(Python 3.12 removed smtpd, so this speaks just enough SMTP for smtplib.)"""
import socketserver
import threading


class Sink(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr):
        self.messages = []
        super().__init__(addr, Handler)


class Handler(socketserver.StreamRequestHandler):
    def say(self, line):
        self.wfile.write((line + "\r\n").encode())

    def handle(self):
        self.say("220 mock smtp")
        rcpt, sender = [], None
        while True:
            line = self.rfile.readline().decode(errors="replace").rstrip("\r\n")
            if not line:
                return
            cmd = line.split(" ", 1)[0].upper()
            if cmd == "EHLO":
                self.say("250-mock")
                self.say("250 8BITMIME")
            elif cmd == "HELO":
                self.say("250 mock")
            elif cmd == "MAIL":
                sender, rcpt = line.split(":", 1)[1].strip(), []
                self.say("250 ok")
            elif cmd == "RCPT":
                rcpt.append(line.split(":", 1)[1].strip().strip("<>"))
                self.say("250 ok")
            elif cmd == "DATA":
                self.say("354 go ahead")
                data = []
                while True:
                    l = self.rfile.readline().decode(errors="replace")
                    if l.rstrip("\r\n") == ".":
                        break
                    data.append(l)
                self.server.messages.append({"from": sender, "to": rcpt, "data": "".join(data)})
                self.say("250 queued")
            elif cmd == "QUIT":
                self.say("221 bye")
                return
            else:
                self.say("250 ok")


def serve():
    srv = Sink(("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
