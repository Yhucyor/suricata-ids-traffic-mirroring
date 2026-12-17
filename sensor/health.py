from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import subprocess
import json


class HealthHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return

        try:
            result = subprocess.run(
                ["/usr/bin/systemctl", "is-active", "--quiet", "suricata.service"],
                timeout=2
            )
            healthy = result.returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            healthy = False

        status_code = 200 if healthy else 503

        response = {
            "status": "healthy" if healthy else "unhealthy",
            "suricata": "active" if healthy else "inactive"
        }

        body = json.dumps(response).encode("utf-8")

        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    server = ThreadingHTTPServer(
        ("0.0.0.0", 8081),
        HealthHandler
    )

    print("Health check server listening on port 8081")
    server.serve_forever()