# Port Scan page: scans the devices found by Discovery and lists open ports with risk notes
from datetime import datetime

import customtkinter as ctk

from core.portscan import DEFAULT_PORTS, risk_note, scan_devices, service_name
from gui.tabs.base_tab import BaseTab
from gui.widgets import MUTED_TEXT, make_card, make_empty_state, make_table
from gui.worker import run_in_background

# (column key, heading text, width in pixels) for the results table
COLUMNS = (
    ("ip", "IP Address", 130),
    ("hostname", "Hostname", 200),
    ("port", "Port", 70),
    ("service", "Service", 110),
    ("risk", "Risk Note", 480),
)

# (card key, label) for the summary cards above the table
CARDS = (
    ("scanned", "Devices Scanned"),
    ("open", "Open Ports"),
    ("risky", "High-Risk Ports"),
    ("checked", "Ports Checked"),
)

# ports attackers target often; their rows are shown in orange
HIGH_RISK_PORTS = {21, 23, 135, 139, 445, 3389, 5900}
HIGH_RISK_COLOR = "#e67e22"


# scans the devices from the discovery page for open ports and explains the risks
class PortScanTab(BaseTab):
    title = "Port Scan"
    description = "Open ports with risk notes"

    # builds the cards, scan controls and results table
    def build(self):
        self.scanning = False
        self.build_cards()
        self.build_controls()
        self.build_table()

    # row of summary cards: devices scanned, open ports, risky ports, ports checked
    def build_cards(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16)
        self.cards = {}
        for index, (key, label) in enumerate(CARDS):
            card = make_card(row)
            card.pack(side="left", fill="x", expand=True, padx=(0 if index == 0 else 8, 0))
            ctk.CTkLabel(card, text=label, text_color=MUTED_TEXT, font=ctk.CTkFont(size=12)).pack(anchor="w", padx=14, pady=(10, 0))
            value = ctk.CTkLabel(card, text="-", font=ctk.CTkFont(size=18, weight="bold"))
            value.pack(anchor="w", padx=14)
            detail = ctk.CTkLabel(card, text="", text_color=MUTED_TEXT, font=ctk.CTkFont(size=11))
            detail.pack(anchor="w", padx=14, pady=(0, 10))
            self.cards[key] = (value, detail)
        self.set_card("scanned", "-", "Not scanned yet")
        self.set_card("checked", str(len(DEFAULT_PORTS)), "Well-known ports per device")

    # scan button, progress bar and progress message; the bar is only shown while scanning
    def build_controls(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=12)
        self.scan_button = ctk.CTkButton(row, text="Scan Ports", width=140, height=34, command=self.start_scan)
        self.scan_button.pack(side="left")
        self.progress = ctk.CTkProgressBar(row)
        self.progress.set(0)
        self.progress_label = ctk.CTkLabel(row, text="", text_color=MUTED_TEXT, width=280, anchor="w")
        self.progress_label.pack(side="left", padx=12)

    # table with one row per open port
    def build_table(self):
        frame, self.table = make_table(self, COLUMNS)
        frame.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.empty_state = make_empty_state(frame, "No scan yet. Run Discovery, then click Scan Ports.")
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        # orange text for ports that are commonly attacked
        self.table.tag_configure("risky", foreground=HIGH_RISK_COLOR)

    # sets the big value and small detail text of one card
    def set_card(self, key, value, detail=""):
        value_label, detail_label = self.cards[key]
        value_label.configure(text=value)
        detail_label.configure(text=detail)

    # starts the scan in a background thread so the window stays responsive
    def start_scan(self):
        if self.scanning:
            return
        devices = getattr(self.app, "devices", [])
        # discovery must run first, because only devices that are up are scanned
        if not any(device["status"] == "up" for device in devices):
            self.progress_label.configure(text="No devices yet. Run Discovery first.")
            self.app.set_status("Port scan needs devices: run Discovery first")
            return
        self.scanning = True
        self.scan_button.configure(state="disabled", text="Scanning...")
        self.progress.set(0)
        self.progress.pack(side="left", fill="x", expand=True, padx=(12, 0), before=self.progress_label)
        self.app.set_status("Scanning ports...")
        # arguments after the function are devices, ports (None = default list), progress callback
        run_in_background(self, scan_devices, devices, None, self.report_progress,
                          on_done=self.show_ports, on_error=self.show_error)

    # called from the worker thread; hands the update to the gui thread
    def report_progress(self, done, total):
        self.after(0, self.show_progress, done / total, f"Scanning device {done} of {total}...")

    # updates the progress bar and message
    def show_progress(self, fraction, message):
        self.progress.set(fraction)
        self.progress_label.configure(text=message)

    # fills the table and cards from the scan result; devices were updated in place
    def show_ports(self, devices):
        self.finish_scan()
        scanned = [device for device in devices if device["status"] == "up"]
        self.table.delete(*self.table.get_children())

        open_count = 0
        risky_count = 0
        hosts_with_ports = 0
        for device in scanned:
            hostname = device["hostname"] or "-"
            if device["open_ports"]:
                hosts_with_ports += 1
            for port in device["open_ports"]:
                risky = port in HIGH_RISK_PORTS
                # ip and port together are unique, so they make a safe row id
                self.table.insert("", "end", iid=f"{device['ip']}:{port}",
                                  values=(device["ip"], hostname, port, service_name(port), risk_note(port)),
                                  tags=("risky",) if risky else ())
                open_count += 1
                risky_count += risky

        if open_count:
            self.empty_state.place_forget()
        else:
            self.empty_state.configure(text=f"No open ports found on {len(scanned)} devices.")
            self.empty_state.place(relx=0.5, rely=0.5, anchor="center")

        self.set_card("scanned", str(len(scanned)), "Last scan " + datetime.now().strftime("%I:%M %p"))
        self.set_card("open", str(open_count), f"On {hosts_with_ports} devices")
        self.set_card("risky", str(risky_count), "Shown in orange")
        self.progress_label.configure(text="")
        self.app.set_status(f"Port scan finished: {open_count} open ports on {len(scanned)} devices")

    # shows a failed scan without crashing the app
    def show_error(self, error):
        self.finish_scan()
        self.progress_label.configure(text=f"Error: {error}")
        self.app.set_status("Port scan failed")

    # re-enables the scan button after a scan ends
    def finish_scan(self):
        self.scanning = False
        self.scan_button.configure(state="normal", text="Scan Ports")
        self.progress.pack_forget()