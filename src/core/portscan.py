import socket
from concurrent.futures import ThreadPoolExecutor
from utils.config import SCAN_THREADS


PORT_INFO = {
    21: ("FTP", "FTP sends passwords in plain text; use SFTP instead"),
    22: ("SSH", "Remote login; use strong passwords or keys and disable root login"),
    23: ("Telnet", "Telnet is unencrypted and should be disabled"),
    25: ("SMTP", "Mail server; make sure it is not an open relay"),
    53: ("DNS", "DNS server; should not be reachable from the internet"),
    80: ("HTTP", "Unencrypted web traffic; prefer HTTPS"),
    110: ("POP3", "Unencrypted mail retrieval; use POP3S"),
    135: ("RPC", "Windows RPC is a common attack target; block it with the firewall"),
    139: ("NetBIOS", "Legacy file sharing; disable if not needed"),
    143: ("IMAP", "Unencrypted mail retrieval; use IMAPS"),
    443: ("HTTPS", "Encrypted web traffic; keep certificates up to date"),
    445: ("SMB", "Windows file sharing; frequent target of ransomware, keep patched"),
    993: ("IMAPS", "Encrypted mail retrieval"),
    995: ("POP3S", "Encrypted mail retrieval"),
    1433: ("MS SQL", "Database should not be exposed on the network"),
    3306: ("MySQL", "Database should not be exposed on the network"),
    3389: ("RDP", "Remote Desktop is heavily attacked; use a VPN and strong passwords"),
    5900: ("VNC", "Remote screen sharing often has weak authentication"),
    8080: ("HTTP-alt", "Alternative web port, often an admin panel or proxy"),
    8443: ("HTTPS-alt", "Alternative encrypted web port, often an admin panel"),
}

DEFAULT_PORTS = sorted(PORT_INFO)

def is_open(ip, port, timeout):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            return sock.connect_ex((ip, port)) == 0
    except OSError:
        return False

def scan_ports(ip, ports = None, timeout = 0.5):
    if ports:
        ports = sorted({p for p in ports if isinstance(p, int) and 0 < p < 65536})
    else:
        ports = DEFAULT_PORTS
    with ThreadPoolExecutor(max_workers=SCAN_THREADS) as pool:
        results = pool.map(lambda port: is_open(ip, port, timeout), ports)
        return [port for port, opened in zip(ports, results) if opened]
    

def service_name(port):
    info = PORT_INFO.get(port)
    return info[0] if info else "Port unknown."

def risk_note(port):
    info = PORT_INFO.get(port)
    return info[1] if info else "Port not known well; check what is using it"


def scan_devices(devices, ports=None, on_progress = None):
    targets = [d for d in devices if d["status"] == "up"]
    for done, device in enumerate(targets, start = 1):
        device["open_ports"] = scan_ports(device["ip"], ports)
        if on_progress:
            on_progress(done, len(targets))
    return devices