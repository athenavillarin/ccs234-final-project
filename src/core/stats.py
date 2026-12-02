# network statistics and health score

# health score weights (they add up to 100)
AVAILABILITY_POINTS = 40
PACKET_LOSS_POINTS = 35
LATENCY_POINTS = 25

# average latency at or below GOOD_LATENCY_MS earns full latency points,
# at or above BAD_LATENCY_MS earns none, and values between scale linearly
GOOD_LATENCY_MS = 20
BAD_LATENCY_MS = 200

# (minimum score, label), checked from the top
HEALTH_LABELS = ((85, "Excellent"), (70, "Good"), (50, "Fair"), (0, "Poor"))


# devices that answered the last ping
def online_devices(devices):
    return [device for device in devices if device.get("status") == "up"]


# mean of a list of numbers, or None when the list is empty
def mean(values):
    return sum(values) / len(values) if values else None


# mean packet loss across all devices; a device with no data counts as fully lost
def average_packet_loss(devices):
    losses = [device.get("packet_loss") for device in devices]
    return mean([100.0 if loss is None else loss for loss in losses]) or 0.0


# mean avg_latency of the online devices that have latency data
def average_latency(devices):
    return mean([device["avg_latency"] for device in online_devices(devices)
                 if device.get("avg_latency") is not None])


# returns a network health score from 0 to 100
def health_score(devices):
    if not devices:
        return 0
    total = len(devices)

    # availability: share of devices that are reachable
    availability = len(online_devices(devices)) / total * AVAILABILITY_POINTS

    # packet loss: lost packets mean retransmissions and dropped connections
    loss = max(0.0, 1.0 - average_packet_loss(devices) / 100.0) * PACKET_LOSS_POINTS

    # latency: lower round-trip time means a more responsive network
    latency_ms = average_latency(devices)
    if latency_ms is None:
        latency = 0.0
    elif latency_ms <= GOOD_LATENCY_MS:
        latency = LATENCY_POINTS
    elif latency_ms >= BAD_LATENCY_MS:
        latency = 0.0
    else:
        latency = (BAD_LATENCY_MS - latency_ms) / (BAD_LATENCY_MS - GOOD_LATENCY_MS) * LATENCY_POINTS

    score = availability + loss + latency
    return int(round(min(100.0, max(0.0, score))))


# turns a 0-100 health score into a word for the gui and reports
def health_label(score):
    for minimum, label in HEALTH_LABELS:
        if score >= minimum:
            return label
    return "Poor"


# rounds a number, keeping None as None
def round_or_none(value, digits):
    return None if value is None else round(value, digits)


# returns summary stats (counts, average/max latency, loss) for a device list
def summarize(devices):
    online = online_devices(devices)
    avg_latencies = [device["avg_latency"] for device in online if device.get("avg_latency") is not None]
    max_latencies = [device["max_latency"] for device in online if device.get("max_latency") is not None]
    score = health_score(devices)
    return {
        "total_devices": len(devices),
        "online_count": len(online),
        "offline_count": len(devices) - len(online),
        "avg_latency": round_or_none(mean(avg_latencies), 2),
        "max_latency": round_or_none(max(max_latencies) if max_latencies else None, 2),
        "min_latency": round_or_none(min(avg_latencies) if avg_latencies else None, 2),
        "avg_packet_loss": round(average_packet_loss(devices), 1) if devices else 0.0,
        "health_score": score,
        "health_label": health_label(score),
    }
