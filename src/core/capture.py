import threading
import time
from datetime import datetime
from pathlib import Path

PORT_NAMES = { 
              20: "FTP", 
              21: "FTP", 
              22: "SSH", 
              23: "Telnet", 
              25: "SMTP", 
              53: "DNS", 
              67: "DHCP", 
              68: "DHCP",
              80: "HTTP", 
              110: "POP3", 
              123: "NTP", 
              143: "IMAP", 
              443: "HTTPS", 
              445: "SMB", 
              993: "IMAPS",
              1900: "SSDP", 
              3389: "RDP", 
              5353: "mDNS", 
              8080: "HTTP",
              8443: "HTTPS",
}
ICMP_TYPES = {
    0: "Echo Reply",
    3: "Destination Unreachable",
    8: "Echo Request",
    11: "Time Exceeded"
}
MAX_PACKETS = 10000

def list_interfaces():
    try:
        from scapy.all import conf
        return [iface.name for iface in conf.ifaces.values()]
    except Exception:
        return []
    
def port_protocol(layer, fallback):
    return PORT_NAMES.get(layer.dport) or PORT_NAMES.get(layer.sport) or fallback

def summarize_packet(pkt):
    from scapy.all import ARP, DNS, Ether, ICMP, IP, IPv6, TCP, UDP
    when = datetime.fromtimestamp(float(pkt.time)).strftime("%H:%M:%S.%f")[:-3]
    src = dst = info = ""
    protocol = "Other"
    
    if pkt.haslayer(ARP):
        arp = pkt[ARP]
        src, dst, protocol = arp.psrc, arp.pdst, "ARP"
        info = f"Who has {arp.pdst}? Tell {arp.psrc}" if arp.op == 1 else f"{arp.psrc} is at {arp.hwsrc}"
    else:
        if pkt.haslayer(IP):
            src, dst, protocol = pkt[IP].src, pkt[IP].dst, "IPv4"
        elif pkt.haslayer(IPv6):
            src, dst, protocol = pkt[IPv6].src, pkt[IPv6].dst, "IPv6"
        elif pkt.haslayer(Ether):
            src, dst = pkt[Ether].src, pkt[Ether].dst
            
        if pkt.haslayer(TCP):
            tcp = pkt[TCP]
            protocol = port_protocol(tcp, "TCP")
            info = f"{tcp.sport} -> {tcp.dport} [{tcp.flags}]"
        elif pkt.haslayer(DNS):
            dns = pkt[DNS]
            protocol = "DNS"
            questions = dns.qd
            first = questions[0] if isinstance(questions, (list, tuple)) else questions
            name = first.qname.decode(errors = "replace").rstrip(".") if first else ""
            info = ("Query " if dns.qr == 0 else "Response ") + name
        elif pkt.haslayer(UDP):
            udp = pkt[UDP]
            protocol = port_protocol(udp, "UDP")
            info = f"{udp.sport} -> {udp.dport}"
        elif pkt.haslayer(ICMP):
            icmp = pkt[ICMP]
            protocol = "ICMP"
            info = ICMP_TYPES.get(icmp.type, f"Type {icmp.type}")
    
    return{
        "time" : when,
        "src" : src,
        "dst" : dst,
        "protocol" : protocol,
        "length" : len(pkt),
        "info" : info or pkt.summary(),
        "raw": pkt,
    }
    
def explain_error(error):
    text = str(error).lower()
    if isinstance(error, PermissionError) or any(word in text for word in ("permission", "denied", "not permitted")):
        return PermissionError("Packet capture needs Admin rights. Run as Admin first.")
    if any(word in text for word in ("wincap", "npcap", "wpcap", "layer 2", "libcap")):
        return RuntimeError("Npcap missing or not functional. Install first then restart.")
    return RuntimeError(f"Packet capture failed: {error}")



# captures packets for a duration and returns a summary list
def capture_packets(interface=None, duration=10, packet_filter=None, on_packet=None, stop_event=None, max_packets=MAX_PACKETS):
    try:
        from scapy.all import AsyncSniffer
    except ImportError as error:
        raise RuntimeError("Scapy not installed. Install first.") from error
    
    packets = []
    limit_reached = threading.Event()
    
    def handle(pkt):
        if limit_reached.is_set():
            return
        try:
            summary = summarize_packet(pkt)
        except Exception:
            summary = {"time": "", "src": "", "dst": "", "protocol": "Other", "length": len(pkt), "info": "Unreadable packet", "raw": pkt}
        packets.append(summary)
        if on_packet:
            on_packet(summary)
        if len(packets) >= max_packets:
            limit_reached.set()
    
    sniffer = AsyncSniffer(iface=interface, filter=packet_filter, prn=handle, store=False)
    error = None
    
    try:
        sniffer.start()
        deadline = None if duration is None else time.time() + duration
        while deadline is None or time.time()<deadline:
            if limit_reached.is_set() or (stop_event and stop_event.is_set()):
                break
            if sniffer.exception is not None:
                break
            time.sleep(0.1)
    except Exception as exc:
        error = error or exc
    finally:
        try:
            sniffer.stop()
        except Exception as exc: 
            error = error or exc
    error = error or sniffer.exception
    if error is not None:
        raise explain_error(error)
    return packets



# saves captured packets to a .pcap file that wireshark can open
def save_pcap(packets, path):
    from scapy.all import wrpcap
    raw = [item["raw"] if isinstance(item, dict) else item for item in packets]
    if not raw:
        raise ValueError("No packets to save.")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wrpcap(str(path), raw)
    return path
