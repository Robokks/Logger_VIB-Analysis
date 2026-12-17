"""Continuously receive JKI Network Stream messages from an RT target."""
import argparse
import dataclasses
import json
import pathlib
import time

import nwstreams as nw


def serializable(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [serializable(item) for item in value]
    if isinstance(value, bytes):
        return {"hex": value.hex()}
    if isinstance(value, dict):
        return {str(key): serializable(item) for key, item in value.items()}
    if isinstance(value, nw.Waveform):
        return {
            "type": "waveform",
            "t0": value.t0,
            "dt": value.dt,
            "sample_rate_hz": 1.0 / value.dt if value.dt else None,
            "sample_count": len(value.y),
            "y": list(value.y),
            "attributes": serializable(value.attributes),
            "error": serializable(value.error),
            "timestamp": serializable(value.timestamp),
        }
    if dataclasses.is_dataclass(value):
        return serializable(dataclasses.asdict(value))
    if hasattr(value, "unix"):
        return {"unix": value.unix, "labview": getattr(value, "lv", None)}
    return repr(value)


class RotatingJsonl:
    def __init__(self, path, max_bytes):
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes

    def write(self, record):
        line = json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n"
        if self.path.exists() and self.path.stat().st_size + len(line.encode("utf-8")) > self.max_bytes:
            previous = self.path.with_suffix(self.path.suffix + ".1")
            previous.unlink(missing_ok=True)
            self.path.replace(previous)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(line)
            stream.flush()


def run(host, local_name, remote_name, output, retry_seconds, idle_reconnect_seconds,
        max_log_mib):
    log = RotatingJsonl(output, max_log_mib * 1024 * 1024)
    received = 0
    while True:
        try:
            print(f"Connecting {local_name} -> {remote_name} at {host}", flush=True)
            with nw.JKIEndpoint(host, my_name=local_name, remote_name=remote_name,
                                retry_for=retry_seconds, timeout=3) as endpoint:
                print("Connected", flush=True)
                last_message = time.monotonic()
                while True:
                    try:
                        message = endpoint.receive(timeout=2)
                    except TimeoutError:
                        if time.monotonic() - last_message >= idle_reconnect_seconds:
                            raise ConnectionError(
                                f"no message for {idle_reconnect_seconds:g} seconds")
                        continue
                    last_message = time.monotonic()
                    received += 1
                    record = {
                        "received_unix": time.time(),
                        "sequence": received,
                        "command": message.command,
                        "arguments": serializable(message.arguments),
                        "msg_id": message.msg_id,
                        "message_id": message.message_id,
                        "wants_ack": message.wants_ack,
                    }
                    log.write(record)
                    sizes = [len(value) if isinstance(value, (list, tuple)) else 1
                             for value in message.arguments]
                    print(f"RX {received} command={message.command!r} argument_sizes={sizes}", flush=True)
        except KeyboardInterrupt:
            return
        except Exception as exc:
            print(f"Disconnected: {exc}; retrying in {retry_seconds:g} s", flush=True)
            time.sleep(retry_seconds)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="192.168.5.111")
    parser.add_argument("--local-name", default="PC")
    parser.add_argument("--remote-name", default="RT")
    parser.add_argument("--output", default="jki_rt_data.jsonl")
    parser.add_argument("--retry-seconds", type=float, default=2.0)
    parser.add_argument("--idle-reconnect-seconds", type=float, default=10.0)
    parser.add_argument("--max-log-mib", type=int, default=100)
    args = parser.parse_args()
    run(args.host, args.local_name, args.remote_name, args.output,
        args.retry_seconds, args.idle_reconnect_seconds, args.max_log_mib)


if __name__ == "__main__":
    main()
