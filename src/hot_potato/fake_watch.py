"""Stand-in for the smartwatch app: prints the vibration commands it receives."""

import argparse
import json
import selectors
import socket


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ports", type=int, nargs="*", default=[5005], help="one port per watch")
    args = parser.parse_args()

    selector = selectors.DefaultSelector()
    for port in args.ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", port))
        selector.register(sock, selectors.EVENT_READ, port)
    print(f"listening on 127.0.0.1, ports {args.ports} (Ctrl+C to stop)", flush=True)
    try:
        while True:
            for key, _ in selector.select():
                message = json.loads(key.fileobj.recv(2048))
                if message["cmd"] == "vibrate":
                    bar = "#" * (message["intensity"] // 4)
                    note = f"{bar:<25} {message['intensity']:>3}% {message['duration_ms']} ms"
                else:
                    note = "-- stop --"
                print(f"{key.data}  {note}", flush=True)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
