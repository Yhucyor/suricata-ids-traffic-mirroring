import http.client
import time

WEB_IP = "10.20.1.20"
WEB_PORT = 80


def http_test(path):
    conn = http.client.HTTPConnection(
        WEB_IP, WEB_PORT, timeout=10
    )

    try:
        conn.connect()
        print("TCP connection established")
        time.sleep(1)

        conn.request("GET", path)
        response = conn.getresponse()

        print("URL:", path)
        print("HTTP Status:", response.status)
        print("Response:", response.read().decode())

        time.sleep(2)

    finally:
        conn.close()
        print("TCP connection closed")


if __name__ == "__main__":
    print("=== NEGATIVE TEST ===")
    http_test("/normal.txt")

    time.sleep(2)

    print("\n=== POSITIVE TEST ===")
    http_test("/positive.txt")