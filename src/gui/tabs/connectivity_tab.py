# Connectivity page: pings the devices found by Discovery and shows latency and packet loss
from datetime import datetime

import customtkinter as ctk

from core import stats
from core.ping import ping_devices
from gui.tabs.base_tab import BaseTab
from gui.widgets import MUTED_TEXT, make_card, make_empty_state, make_table
from gui.worker import run_in_background

# (column key, heading text, width in pixels) for the results table
COLUMNS = (
    ("ip", "IP Address", 130),
    ("hostname", "Hostname", 240),
    ("status", "Status", 80),
    ("avg", "Avg (ms)", 90),
    ("max", "Max (ms)", 90),
    ("loss", "Loss (%)", 90),
)

# (card key, label) for the summary cards above the table
CARDS = (
    ("pinged", "Devices Pinged"),
    ("online", "Online"),
    ("latency", "Average Latency"),
    ("loss", "Average Packet Loss"),
)

# row colours; plain tk rows need one colour string
DOWN_COLOR = "#e74c3c"
WARN_COLOR = "#e67e22"

# a device is flagged when it loses this much or answers this slowly (same limits as the Security page)
WARN_LOSS = 10.0
WARN_LATENCY_MS = 200.0


# "12.3" style text, or "-" when the value was never measured
def number(value):
    return "-" if value is None else f"{value:.1f}"


# pings the devices from the discovery page and shows response time and packet loss
class ConnectivityTab(BaseTab):
    title = "Connectivity"
    description = "Ping selected devices: response time, average and max latency, packet loss"

    # builds the cards, controls and results table
    def build(self):
        self.testing = False
        self.build_cards()
        self.build_controls()
        self.build_table()

    # row of summary cards: devices pinged, online, average latency, average loss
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
        self.set_card("pinged", "-", "Not tested yet")

    # ping button, progress bar and progress message; the bar is only shown while testing
    def build_controls(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=12)
        self.test_button = ctk.CTkButton(row, text="Ping Devices", width=140, height=34, command=self.start_test)
        self.test_button.pack(side="left")
        self.progress = ctk.CTkProgressBar(row)
        self.progress.set(0)
        self.progress_label = ctk.CTkLabel(row, text="", text_color=MUTED_TEXT, width=280, anchor="w")
        self.progress_label.pack(side="left", padx=12)

    # table with one row per device
    def build_table(self):
        frame, self.table = make_table(self, COLUMNS)
        frame.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.empty_state = make_empty_state(frame, "No results yet. Run Discovery, then click Ping Devices.")
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        # red for unreachable devices, orange for slow or lossy ones
        self.table.tag_configure("down", foreground=DOWN_COLOR)
        self.table.tag_configure("warn", foreground=WARN_COLOR)

    # sets the big value and small detail text of one card
    def set_card(self, key, value, detail=""):
        value_label, detail_label = self.cards[key]
        value_label.configure(text=value)
        detail_label.configure(text=detail)

    # starts pinging in a background thread so the window stays responsive
    def start_test(self):
        if self.testing:
            return
        devices = getattr(self.app, "devices", [])
        if not devices:
            self.progress_label.configure(text="No devices yet. Run Discovery first.")
            self.app.set_status("Connectivity test needs devices: run Discovery first")
            return
        self.testing = True
        self.test_button.configure(state="disabled", text="Testing...")
        self.progress.set(0)
        self.progress.pack(side="left", fill="x", expand=True, padx=(12, 0), before=self.progress_label)
        self.app.set_status("Pinging devices...")
        # ping_devices updates the device dicts in place, so the other pages see the results too
        run_in_background(self, ping_devices, devices, self.report_progress,
                          on_done=self.show_results, on_error=self.show_error)

    # called from the worker thread; hands the update to the gui thread
    def report_progress(self, fraction, message):
        self.after(0, self.show_progress, fraction, message)

    # updates the progress bar and message
    def show_progress(self, fraction, message):
        self.progress.set(fraction)
        self.progress_label.configure(text=message)

    # row colour: down is red, high loss or slow replies are orange
    def row_tag(self, device):
        if device.get("status") == "down":
            return "down"
        loss = device.get("packet_loss")
        average = device.get("avg_latency")
        if (loss is not None and loss >= WARN_LOSS) or (average is not None and average >= WARN_LATENCY_MS):
            return "warn"
        return ""

    # fills the table and cards from the ping results
    def show_results(self, devices):
        self.finish_test()
        self.table.delete(*self.table.get_children())
        for device in devices:
            tag = self.row_tag(device)
            self.table.insert("", "end", iid=device["ip"],
                              values=(device["ip"], device.get("hostname") or "-", str(device.get("status", "")).upper(),
                                      number(device.get("avg_latency")), number(device.get("max_latency")),
                                      number(device.get("packet_loss"))),
                              tags=(tag,) if tag else ())
        if devices:
            self.empty_state.place_forget()

        summary = stats.summarize(devices)
        average = summary["avg_latency"]
        self.set_card("pinged", str(len(devices)), "Last test " + datetime.now().strftime("%I:%M %p"))
        self.set_card("online", str(summary["online_count"]), f"{summary['offline_count']} offline")
        self.set_card("latency", "-" if average is None else f"{average:.1f} ms",
                      "" if summary["max_latency"] is None else f"Worst {summary['max_latency']:.1f} ms")
        self.set_card("loss", f"{summary['avg_packet_loss']:.1f}%", "Orange = lossy or slow, red = down")
        self.progress_label.configure(text="")
        self.app.set_status(f"Connectivity test finished: {summary['online_count']} of {len(devices)} devices online")

    # shows a failed test without crashing the app
    def show_error(self, error):
        self.finish_test()
        self.progress_label.configure(text=f"Error: {error}")
        self.app.set_status("Connectivity test failed")

    # re-enables the button after a test ends
    def finish_test(self):
        self.testing = False
        self.test_button.configure(state="normal", text="Ping Devices")
        self.progress.pack_forget()
