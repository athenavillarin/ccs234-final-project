# connectivity testing: ping, response time, packet loss
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from utils import config
from utils.device import now_iso

IS_WINDOWS = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"

# stops a console window from flashing for every ping when run from the gui on windows
NO_WINDOW = subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0

# round-trip time in one echo reply line; windows prints "time<1ms" or "time=12ms",
# linux/mac print "time=12.3 ms"
RTT_PATTERN = re.compile(r"time\s*([=<])\s*(\d+(?:\.\d+)?)\s*ms", re.IGNORECASE)


# builds the os ping command for `count` icmp echo requests
def build_command(ip, count, timeout_ms):
    if IS_WINDOWS:
        # -n = number of echo requests, -w = per-reply timeout in milliseconds
        return ["ping", "-n", str(count), "-w", str(timeout_ms), ip]
    if IS_MAC:
        # macos: -W is the per-reply wait time in milliseconds
        return ["ping", "-c", str(count), "-W", str(timeout_ms), ip]
    # linux: -W is the per-reply wait time in whole seconds (minimum 1)
    return ["ping", "-c", str(count), "-W", str(max(1, timeout_ms // 1000)), ip]


# extracts the rtt (ms) of every real echo reply in the ping output
def parse_rtts(output):
    rtts = []
    for line in output.splitlines():
        # a genuine echo reply always carries the ttl of the reply packet; windows
        # "destination host unreachable" lines come from the router and have no ttl
        if "ttl=" not in line.lower():
            continue
        match = RTT_PATTERN.search(line)
        if not match:
            continue
        sign, value = match.groups()
        # "time<1ms" means sub-millisecond, so it is counted as 0.5 ms
        rtts.append(0.5 if sign == "<" else float(value))
    return rtts


# pings one host and returns {"avg_latency", "max_latency", "packet_loss", "status"}
def ping_host(ip, count=None, timeout_ms=None):
    count = count or config.PING_COUNT
    timeout_ms = timeout_ms or config.PING_TIMEOUT_MS
    # each request may wait up to timeout_ms (plus ~1 s between requests), with a small margin
    process_timeout = count * (timeout_ms / 1000 + 1) + 2
    try:
        result = subprocess.run(build_command(ip, count, timeout_ms), capture_output=True, text=True,
                                errors="replace", timeout=process_timeout, creationflags=NO_WINDOW)
        output = result.stdout
    except (subprocess.TimeoutExpired, OSError):
        output = ""

    # never count more replies than requests sent (duplicate replies can happen)
    rtts = parse_rtts(output)[:count]
    received = len(rtts)
    # packet loss = share of echo requests that got no reply
    packet_loss = round((count - received) / count * 100, 1)
    if not rtts:
        return {"avg_latency": None, "max_latency": None, "packet_loss": packet_loss, "status": "down"}
    return {
        "avg_latency": round(sum(rtts) / received, 2),
        "max_latency": round(max(rtts), 2),
        "packet_loss": packet_loss,
        "status": "up",
    }


# pings every device in the list and updates each dict in place
# on_progress(fraction, message) is called from a worker thread as each host finishes
def ping_devices(devices, on_progress=None, count=None, timeout_ms=None):
    total = len(devices)
    if total == 0:
        return devices
    # pinging is mostly waiting on the network, so many hosts are pinged in parallel threads
    with ThreadPoolExecutor(max_workers=config.SCAN_THREADS) as pool:
        futures = {pool.submit(ping_host, device["ip"], count, timeout_ms): device for device in devices}
        for completed, future in enumerate(as_completed(futures), 1):
            device = futures[future]
            device.update(future.result())
            # last_seen only moves forward when the host actually answered
            if device["status"] == "up":
                device["last_seen"] = now_iso()
            if on_progress:
                on_progress(completed / total, f"Pinged {device['ip']} ({completed}/{total})")
    return devices
