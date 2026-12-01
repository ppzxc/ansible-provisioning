"""가짜 Service: HTTPS로 응답하되 상태는 항상 500(도달 확인은 HTTP 상태를 보지 않는다). 인자: 주소 포트 인증서 키."""

import http.server
import ssl
import sys


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(500)
        self.end_headers()

    def log_message(self, *args):
        pass


addr, port, cert, key = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(cert, key)
server = http.server.ThreadingHTTPServer((addr, port), Handler)
server.socket = ctx.wrap_socket(server.socket, server_side=True)
server.serve_forever()
