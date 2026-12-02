import ipaddress
from core.portscan import risk_note, service_name

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}

# open lan ports. organized via risk level
HIGH_RISK_PORTS = {21, 23, 1433, 3306, 5900}
MID_RISK_PORTS = {25, 53, 80, 110, 135, 139, 143, 445, 8080}

LOSS_HIGH = 50.0
LOSS_MID = 10.0
LOSS_LOW = 1.0
LATENCY_MEDIUM_MS = 200.0
SPIKE_LOW_MS = 500.0

#general advice for all networks.
GENERAL_TIPS = [
    "Change the default router password and keep the router firmware up to date.",
    "Use WPA2 or WPA3 for Wi-Fi with a long passphrase, and turn off WPS.",
    "Put smart-home and guest devices on a separate guest network.",
    "Turn off services you do not use, such as Telnet, FTP and remote desktop.",
    "Keep Windows and device software updated so known holes are patched.",
]

#device hostname/ip. 
def device_label(device):
    hostname = device.get("hostname", "")
    return f"{device['ip']} ({hostname})" if hostname else device["ip"]

#sort ips numerically with unparsable ones last
def ip_key(ip):
    try:
        return (0, int(ipaddress.ip_address(ip)))
    except ValueError:
        return (1, 0)

#find dict: device and text then feed table columns. message is full line 
def issue(severity, device, message): 
    label = device_label(device)
    return {"severity": severity, "ip": device["ip"], "device": label, "text": message, "message": f"{label}: {message}"}

#open port severity
def port_severity(port):
    if port in HIGH_RISK_PORTS:
        return "high"
    if port in MID_RISK_PORTS:
        return "medium"
    return "low"

#findings for device not responding to pings
def unreachable(device):
    message = "Host unreachable. Check if host is online or if firewall is blocking it."
    if device.get("last_seen"):
        message += f"Last seen {device['last_seen']}."
    return [issue("medium", device, message)]

#packet loss and latency for devices
def connectivity(device):
    found = []
    loss = device.get("packet_loss")
    if loss is not None and loss >= LOSS_LOW:
        severity = "high" if loss >= LOSS_HIGH else "medium" if loss >= LOSS_MID else "low"
        found.append(issue(severity, device, f"{loss:g}% packet loss. Connection unreliable. Check signal strength or cable."))
    average = device.get("avg_latency")
    if average is not None and average >= LATENCY_MEDIUM_MS:
            found.append(issue("medium", device, f"High latency ({average:g} ms on average). Responses are slow."))
    peak = device.get("max_latency")
    if peak is not None and peak >= SPIKE_LOW_MS and (average is None or average < LATENCY_MEDIUM_MS):
            found.append(issue("low", device, f"Latency spikes to {peak:g} ms. Link is unstable at times"))
    return found
    
#device open ports.  
def port_issues(device):
    return [issue(port_severity(port), device, f"{service_name(port)} (port {port}) is open: {risk_note(port)}")
            for port in device.get("open_ports", [])]

#list devices with unidentified makers
def unknown_vendor(devices):
    unknown = [d["ip"] for d in devices if d.get("mac") and not d.get("vendor")]
    if not unknown:
        return[]
    shown = ", ". join(unknown[:5]) + (", ..." if len(unknown) > 5 else "")
    plural = "s" if len(unknown) != 1 else ""
    text = (f"{len(unknown)} device{plural} could not not be identified ({shown}). Check each one that is in the network" )
    return [{"severity": "low", "ip": unknown[0], "device": "", "text": text, "message": text}]

#return findings such as dicts with severity, ip and message. Important/serious ones take priority
def find_issues(devices):
    found = []
    for device in devices:
        if device["status"] == "down":
            found += unreachable(device)
        else:
            found+= connectivity(device)
            found+= port_issues(device)
    found += unknown_vendor(devices)
    
    #connectivity never measured when no devices has latency data and none is down
    measured = any(d.get("avg_latency") is not None or d["status"] == "down" for d in devices)
    if devices and not measured:
        text = "No connection results yet. Run Connectivity to check latency and packet loss."
        found.append({"severity": "info", "ip": "", "device": "", "text": text, "message": text})
    return sorted(found, key=lambda item: (SEVERITY_ORDER[item["severity"]], ip_key(item["ip"])))


# returns a list of recommendation strings for the given devices
def recommend(devices):
    if not devices:
        return ["[INFO] no Devices to check. Run discover first."]
    findings = find_issues(devices)
    if not findings:
        return ["[INFO] No problems found in the latest scan."]
    return [f"[{item['severity'].upper()}] {item['message']}" for item in findings]


