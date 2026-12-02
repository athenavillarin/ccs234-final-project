# Connectivity page: ping devices, per-device latency/loss table, summary stats and a latency chart
import customtkinter as ctk

from core.ping import ping_devices
from core.stats import summarize
from gui.charts import embed_figure, refresh_canvas, show_empty, style_axes, theme_colors
from gui.tabs.base_tab import BaseTab
from gui.widgets import MUTED_TEXT, make_card, make_empty_state, make_table
from gui.worker import run_in_background
from utils import config

# (column key, heading text, width in pixels) for the statistics table
COLUMNS = (
    ("ip", "IP Address", 130),
    ("hostname", "Hostname", 200),
    ("status", "Status", 70),
    ("avg_latency", "Avg Latency (ms)", 120),
    ("max_latency", "Max Latency (ms)", 120),
    ("packet_loss", "Packet Loss (%)", 110),
)

# (card key, label) for the summary cards above the table
CARDS = (
    ("online", "Online / Total"),
    ("latency", "Avg Latency"),
    ("loss", "Packet Loss"),
    ("health", "Health Score"),
)

# echo requests per device the user can choose from
PING_COUNTS = ("2", "4", "8")

# latency thresholds (ms) for bar colors: green up to GOOD, amber up to FAIR, red above
GOOD_LATENCY_MS = 50
FAIR_LATENCY_MS = 150

# at most this many bars, so device labels stay readable
MAX_BARS = 12

# (light, dark) text colors for the health label, matching the chart palette
GREEN_TEXT = ("#1A7F4B", "#5BD69A")
AMBER_TEXT = ("#B45309", "#F5B041")
RED_TEXT = ("#C0392B", "#E05A5A")
HEALTH_TEXT = {"Excellent": GREEN_TEXT, "Good": GREEN_TEXT, "Fair": AMBER_TEXT, "Poor": RED_TEXT}

# outlined secondary button colors (light, dark)
ACCENT = ("#1F6AA5", "#3B8ED0")
SECONDARY_HOVER = ("#DCE2EA", "#303136")

CHART_TITLE = "Average latency per device"
EMPTY_TABLE_TEXT = "Run a Network Discovery scan first, then click Ping All Devices."


# a device has ping data once it answered (latency known) or failed a ping (down);
# discovery alone marks devices "up" with no latency yet
def has_ping_data(device):
    return device.get("avg_latency") is not None or device.get("status") == "down"


# "12.3 ms" or an em dash when the host never answered
def format_latency(value):
    return "\u2014" if value is None else f"{value:.1f} ms"


# "25.0%" or an em dash before the device has been pinged
def format_loss(device):
    return f"{device['packet_loss']:.1f}%" if has_ping_data(device) else "\u2014"


# tests reachability and response time of discovered devices and shows the statistics
class ConnectivityTab(BaseTab):
    title = "Connectivity"
    description = "Ping selected devices: response time, average and max latency, packet loss"

    # builds the cards, action bar, table and chart
    def build(self):
        self.pinging = False
        self.build_cards()
        self.build_actions()
        self.build_content()
        self.refresh(self.app.devices)

    # row of summary cards, same layout as the discovery page
    def build_cards(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16)
        self.cards = {}
        for index, (key, label) in enumerate(CARDS):
            card = make_card(row)
            card.pack(side="left", fill="x", expand=True, padx=(0 if index == 0 else 8, 0))
            ctk.CTkLabel(card, text=label, text_color=MUTED_TEXT, font=ctk.CTkFont(size=12)).pack(anchor="w", padx=14, pady=(10, 0))
            value = ctk.CTkLabel(card, text="\u2014", font=ctk.CTkFont(size=18, weight="bold"))
            value.pack(anchor="w", padx=14)
            detail = ctk.CTkLabel(card, text="", text_color=MUTED_TEXT, font=ctk.CTkFont(size=11))
            detail.pack(anchor="w", padx=14, pady=(0, 10))
            self.cards[key] = (value, detail)
        # remember the theme default so the health value can go back to it
        self.default_value_color = self.cards["health"][0].cget("text_color")

    # ping buttons, ping count selector, progress bar and status message
    def build_actions(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=12)
        self.ping_all_button = ctk.CTkButton(row, text="Ping All Devices", width=140, height=34,
                                             command=self.ping_all)
        self.ping_all_button.pack(side="left")
        self.ping_selected_button = ctk.CTkButton(row, text="Ping Selected", width=120, height=34,
                                                  fg_color="transparent", border_width=1, border_color=ACCENT,
                                                  text_color=ACCENT, hover_color=SECONDARY_HOVER,
                                                  command=self.ping_selected)
        self.ping_selected_button.pack(side="left", padx=(8, 0))

        ctk.CTkLabel(row, text="Ping count", text_color=MUTED_TEXT).pack(side="left", padx=(16, 6))
        default_count = str(config.PING_COUNT) if str(config.PING_COUNT) in PING_COUNTS else "4"
        self.count_selector = ctk.CTkSegmentedButton(row, values=list(PING_COUNTS), width=120, height=30)
        self.count_selector.set(default_count)
        self.count_selector.pack(side="left")

        # the bar is only packed while a ping run is in progress
        self.progress = ctk.CTkProgressBar(row)
        self.progress.set(0)
        self.progress_label = ctk.CTkLabel(row, text="", text_color=MUTED_TEXT, width=220, anchor="w")
        self.progress_label.pack(side="left", padx=12)

    # statistics table on top, latency chart below; stacked so six columns fit at 1150x720
    def build_content(self):
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        content.grid_columnconfigure(0, weight=1)
        # table and chart share the spare height equally; the table scrolls when it fills up
        content.grid_rowconfigure(0, weight=1, uniform="content")
        content.grid_rowconfigure(1, weight=1, uniform="content")

        frame, self.table = make_table(content, COLUMNS, height=6)
        frame.grid(row=0, column=0, sticky="nsew")
        self.empty_state = make_empty_state(frame, EMPTY_TABLE_TEXT)
        self.table.tag_configure("down", foreground=theme_colors()["red"])

        chart_card = make_card(content)
        chart_card.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        self.fig, self.ax, self.canvas = embed_figure(chart_card, figsize=(5, 2.2))

    # sets the big value and small detail text of one card
    def set_card(self, key, value, detail="", value_color=None):
        value_label, detail_label = self.cards[key]
        value_label.configure(text=value, text_color=value_color or self.default_value_color)
        detail_label.configure(text=detail)

    # redraws cards, table and chart from a device list
    def refresh(self, devices):
        self.update_cards(devices)
        self.update_table(devices)
        self.update_chart(devices)

    # fills the summary cards; latency, loss and health only use devices that were pinged
    def update_cards(self, devices):
        online = sum(1 for device in devices if device.get("status") == "up")
        self.set_card("online", f"{online} / {len(devices)}" if devices else "\u2014",
                      "Devices reachable" if devices else "No devices yet")

        pinged = [device for device in devices if has_ping_data(device)]
        if not pinged:
            hint = "Not pinged yet" if devices else ""
            self.set_card("latency", "\u2014", hint)
            self.set_card("loss", "\u2014", hint)
            self.set_card("health", "\u2014", "Ping devices to calculate" if devices else "")
            return

        summary = summarize(pinged)
        if summary["avg_latency"] is None:
            self.set_card("latency", "\u2014", "No replies")
        else:
            self.set_card("latency", f"{summary['avg_latency']:.1f} ms",
                          f"Min {summary['min_latency']:.1f} / Max {summary['max_latency']:.1f} ms")
        self.set_card("loss", f"{summary['avg_packet_loss']:.1f}%", "Average across devices")
        detail = summary["health_label"]
        if len(pinged) < len(devices):
            detail += f" \u00b7 {len(pinged)} of {len(devices)} pinged"
        self.set_card("health", f"{summary['health_score']} / 100", detail,
                      value_color=HEALTH_TEXT[summary["health_label"]])

    # one row per device; the ip is the row id so selections map back to devices
    def update_table(self, devices):
        selected = set(self.table.selection())
        self.table.delete(*self.table.get_children())
        for device in devices:
            pinged = has_ping_data(device)
            self.table.insert("", "end", iid=device["ip"], tags=("down",) if device["status"] == "down" else (),
                              values=(device["ip"], device.get("hostname") or "-", device["status"].upper(),
                                      format_latency(device.get("avg_latency")) if pinged else "\u2014",
                                      format_latency(device.get("max_latency")) if pinged else "\u2014",
                                      format_loss(device)))
        # keep the user's selection across refreshes
        still_there = [ip for ip in selected if self.table.exists(ip)]
        if still_there:
            self.table.selection_set(still_there)
        if devices:
            self.empty_state.place_forget()
        else:
            self.empty_state.place(relx=0.5, rely=0.5, anchor="center")

    # bar color by latency: green fast, amber slow, red very slow or unreachable
    def bar_color(self, device, colors):
        latency = device.get("avg_latency")
        if device["status"] == "down" or latency is None or device.get("packet_loss", 0) >= 100:
            return colors["red"]
        if latency <= GOOD_LATENCY_MS:
            return colors["green"]
        if latency <= FAIR_LATENCY_MS:
            return colors["amber"]
        return colors["red"]

    # bar chart of average latency per pinged device, worst first, with loss % labels
    def update_chart(self, devices):
        pinged = [device for device in devices if has_ping_data(device)]
        if not pinged:
            show_empty(self.fig, self.ax, "No ping data yet", title=CHART_TITLE)
            refresh_canvas(self.canvas)
            return

        # unreachable devices first, then slowest; capped so labels stay readable
        ordered = sorted(pinged, key=lambda d: (d.get("avg_latency") is not None, -(d.get("avg_latency") or 0)))
        shown = ordered[:MAX_BARS]
        title = CHART_TITLE if len(pinged) <= MAX_BARS else f"{CHART_TITLE} (slowest {MAX_BARS} of {len(pinged)})"

        self.ax.clear()
        colors = style_axes(self.fig, self.ax, title=title, ylabel="Avg latency (ms)")
        latencies = [d["avg_latency"] for d in shown if d.get("avg_latency") is not None]
        top = max(latencies + [10.0])
        positions = range(len(shown))
        # unreachable hosts have no latency, so they get a faint full-height red bar instead
        heights = [d["avg_latency"] if d.get("avg_latency") is not None else top for d in shown]
        alphas = [1.0 if d.get("avg_latency") is not None else 0.25 for d in shown]
        bars = self.ax.bar(positions, heights, width=0.6, color=[self.bar_color(d, colors) for d in shown])
        for bar, alpha in zip(bars, alphas):
            bar.set_alpha(alpha)

        # label each bar: "DOWN" for unreachable, loss % when some packets were lost
        for bar, device in zip(bars, shown):
            if device.get("avg_latency") is None:
                label, color = "DOWN", colors["red"]
            elif device.get("packet_loss", 0) > 0:
                label, color = f"{device['packet_loss']:.0f}% loss", colors["amber"]
            else:
                continue
            self.ax.annotate(label, (bar.get_x() + bar.get_width() / 2, bar.get_height()), xytext=(0, 3),
                             textcoords="offset points", ha="center", va="bottom", fontsize=7, color=color)

        self.ax.set_xticks(list(positions))
        self.ax.set_xticklabels([d["ip"] for d in shown], rotation=30, ha="right")
        # headroom above the tallest bar for the annotations
        self.ax.set_ylim(0, top * 1.2)
        refresh_canvas(self.canvas)

    # called by the app whenever another page updates the shared device list
    def on_devices_updated(self, devices):
        self.refresh(devices)

    # pings every device found by the latest discovery scan
    def ping_all(self):
        if not self.app.devices:
            self.progress_label.configure(text="No devices. Run a Discovery scan first.")
            return
        self.start_ping(self.app.devices)

    # pings only the devices selected in the table
    def ping_selected(self):
        selected = set(self.table.selection())
        targets = [device for device in self.app.devices if device["ip"] in selected]
        if not targets:
            self.progress_label.configure(text="Select one or more devices in the table first.")
            return
        self.start_ping(targets)

    # runs ping_devices in a background thread so the window stays responsive
    def start_ping(self, targets):
        if self.pinging:
            return
        self.pinging = True
        count = int(self.count_selector.get())
        # the list being pinged; if discovery replaces it meanwhile, the results are stale
        device_list = self.app.devices
        self.set_buttons_state("disabled")
        self.ping_all_button.configure(text="Pinging...")
        self.progress.set(0)
        self.progress.pack(side="left", fill="x", expand=True, padx=(12, 0), before=self.progress_label)
        self.progress_label.configure(text=f"Pinging {len(targets)} device(s)...")
        self.app.set_status(f"Pinging {len(targets)} device(s), {count} echo requests each...")
        run_in_background(self, ping_devices, targets, self.report_progress, count,
                          on_done=lambda result: self.show_results(device_list, result),
                          on_error=self.show_error)

    # called from the worker thread; hands the update to the gui thread
    def report_progress(self, fraction, message):
        self.after(0, self.show_progress, fraction, message)

    # updates the progress bar and message
    def show_progress(self, fraction, message):
        self.progress.set(fraction)
        self.progress_label.configure(text=message)

    # shows the results and shares the updated latency/loss with the other pages
    def show_results(self, device_list, pinged):
        self.finish_ping()
        if device_list is not self.app.devices:
            # a new discovery scan replaced the devices while pinging
            self.progress_label.configure(text="Device list changed during ping; run it again.")
            self.app.set_status("Ping results discarded: device list changed")
            return
        up = sum(1 for device in pinged if device["status"] == "up")
        self.progress_label.configure(text=f"{up} of {len(pinged)} device(s) replied")
        # update_devices broadcasts on_devices_updated, which also refreshes this page
        self.app.update_devices(self.app.devices)
        self.app.set_status(f"Ping finished: {up}/{len(pinged)} devices reachable")

    # shows a failed ping run without crashing the app
    def show_error(self, error):
        self.finish_ping()
        self.progress_label.configure(text=f"Error: {error}")
        self.app.set_status("Ping failed")

    # enables or disables every control that starts a ping
    def set_buttons_state(self, state):
        self.ping_all_button.configure(state=state)
        self.ping_selected_button.configure(state=state)
        self.count_selector.configure(state=state)

    # re-enables the controls after a ping run ends
    def finish_ping(self):
        self.pinging = False
        self.set_buttons_state("normal")
        self.ping_all_button.configure(text="Ping All Devices")
        self.progress.pack_forget()
