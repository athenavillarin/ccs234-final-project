# txt and csv report generation
import csv
import ipaddress
from datetime import datetime
from pathlib import Path

# friendly names for the summary keys that stats.summarize is expected to return;
# any other key is shown too, with its name made readable
SUMMARY_LABELS = {
    "total": "Total devices",
    "up": "Devices up",
    "down": "Devices down",
    "total_devices": "Total devices",
    "online_count": "Devices online",
    "offline_count": "Devices offline",
    "avg_latency": "Average latency (ms)",
    "max_latency": "Maximum latency (ms)",
    "min_latency": "Minimum latency (ms)",
    "avg_packet_loss": "Average packet loss (%)",
    "packet_loss": "Packet loss (%)",
    "health_score": "Health score (0-100)",
    "health_label": "Health rating",
}

# (device key, heading) for the device table; the pdf report uses the same columns
TABLE_COLUMNS = (
    ("ip", "IP Address"),
    ("hostname", "Hostname"),
    ("mac", "MAC Address"),
    ("vendor", "Vendor"),
    ("status", "Status"),
    ("avg", "Avg ms"),
    ("max", "Max ms"),
    ("loss", "Loss %"),
    ("ports", "Open Ports"),
)

# (device key, heading) for the csv file, which keeps every field
CSV_COLUMNS = (
    ("ip", "IP Address"),
    ("hostname", "Hostname"),
    ("mac", "MAC Address"),
    ("vendor", "Vendor"),
    ("status", "Status"),
    ("avg_latency", "Avg Latency (ms)"),
    ("max_latency", "Max Latency (ms)"),
    ("packet_loss", "Packet Loss (%)"),
    ("open_ports", "Open Ports"),
    ("last_seen", "Last Seen"),
)

# longer text is cut in the plain text table so the lines stay readable
MAX_CELL = 32


# current local time for the report header
def timestamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# sort key that orders devices by ip address numerically, unparsable ips last
def ip_sort_key(device):
    try:
        return (0, int(ipaddress.ip_address(device.get("ip", ""))))
    except ValueError:
        return (1, 0)


# devices in ip order, so the reports read the same way every time
def sorted_devices(devices):
    return sorted(devices, key=ip_sort_key)


# one decimal place, or "-" when the value was never measured
def number(value):
    return "-" if value is None else f"{float(value):.1f}"


# cuts text to the limit and marks the cut with three dots
def shorten(text, limit=MAX_CELL):
    return text if len(text) <= limit else text[:limit - 3] + "..."


# turns one device dict into display strings, shared by the txt and pdf reports
def device_row(device):
    ports = device.get("open_ports") or []
    return {
        "ip": device.get("ip", ""),
        "hostname": device.get("hostname") or "-",
        "mac": device.get("mac") or "-",
        "vendor": device.get("vendor") or "-",
        "status": str(device.get("status", "")).upper(),
        "avg": number(device.get("avg_latency")),
        "max": number(device.get("max_latency")),
        "loss": number(device.get("packet_loss")),
        "ports": ", ".join(str(port) for port in ports) if ports else "-",
    }


# turns the summary dict into (label, text) pairs, whatever keys it has
def summary_rows(summary):
    rows = []
    for key, value in (summary or {}).items():
        label = SUMMARY_LABELS.get(key, key.replace("_", " ").capitalize())
        if value is None:
            text = "-"
        elif isinstance(value, float):
            text = f"{value:.1f}"
        else:
            text = str(value)
        rows.append((label, text))
    return rows


# creates the folder for the file if needed and returns the path as a Path
def prepare_path(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


# writes a plain text report and returns its path
def write_txt(devices, summary, path):
    path = prepare_path(path)
    lines = ["NETWORK MONITORING REPORT", "=" * 25, f"Generated: {timestamp()}", "", "SUMMARY", "-" * 7]

    rows = summary_rows(summary)
    if rows:
        width = max(len(label) for label, _ in rows)
        lines += [f"{label:<{width}} : {text}" for label, text in rows]
    else:
        lines.append("No summary available.")

    lines += ["", "DEVICES", "-" * 7]
    table = [{key: shorten(text) for key, text in device_row(d).items()} for d in sorted_devices(devices)]
    if table:
        # each column is as wide as its longest value or its heading
        widths = [max(len(heading), *(len(row[key]) for row in table)) for key, heading in TABLE_COLUMNS]
        header = "  ".join(f"{heading:<{w}}" for (_, heading), w in zip(TABLE_COLUMNS, widths))
        lines += [header.rstrip(), "  ".join("-" * w for w in widths)]
        for row in table:
            lines.append("  ".join(f"{row[key]:<{w}}" for (key, _), w in zip(TABLE_COLUMNS, widths)).rstrip())
    else:
        lines.append("No devices found.")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# makes a value safe for a csv cell: lists become "80;443", None becomes empty, and text that
# a spreadsheet would run as a formula (hostnames come from the network) gets a leading quote
def csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = ";".join(str(item) for item in value)
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


# writes a csv report of the device list and returns its path
def write_csv(devices, path):
    path = prepare_path(path)
    # utf-8 with a byte order mark, so excel on windows shows accents correctly
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow([heading for _, heading in CSV_COLUMNS])
        for device in sorted_devices(devices):
            writer.writerow([csv_cell(device.get(key)) for key, _ in CSV_COLUMNS])
    return path