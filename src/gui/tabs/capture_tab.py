# Capture page: live packet capture on one interface with a protocol summary and .pcap export
import threading
import time
from collections import Counter, deque
from datetime import datetime

import customtkinter as ctk

from core.capture import capture_packets, list_interfaces, save_pcap
from gui.tabs.base_tab import BaseTab
from gui.widgets import MUTED_TEXT, make_card, make_empty_state, make_table
from gui.worker import run_in_background

# (column key, heading text, width in pixels) for the packet table
COLUMNS = (
    ("no", "No.", 60),
    ("time", "Time", 110),
    ("src", "Source", 150),
    ("dst", "Destination", 150),
    ("protocol", "Protocol", 80),
    ("length", "Length", 70),
    ("info", "Info", 320),
)

# (card key, label) for the summary cards above the table
CARDS = (
    ("packets", "Packets"),
    ("data", "Data Captured"),
    ("protocol", "Top Protocol"),
    ("state", "Status"),
)

# capture lengths offered in the drop-down, in seconds
DURATIONS = {"10 seconds": 10, "30 seconds": 30, "1 minute": 60, "2 minutes": 120}

# menu entry that lets scapy choose the interface that has the default route
DEFAULT_INTERFACE = "Default"

# the table is refreshed this often while capturing, in at most BATCH rows per refresh
POLL_MS = 200
BATCH = 300


# "1.4 MB" style size text
def format_size(count):
    size = float(count)
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


# captures packets in the background, shows them live and saves them as .pcap for wireshark
class CaptureTab(BaseTab):
    title = "Capture"
    description = "Packet capture with Wireshark-compatible export"

    # builds the cards, capture controls and packet table, then loads the interface list
    def build(self):
        self.capturing = False
        self.stop_event = None
        self.duration = 10
        self.started = 0.0
        # the capture thread drops packets in here; the gui thread moves them into the table
        self.pending = deque()
        self.packets = []
        self.shown = 0
        self.total_bytes = 0
        self.protocols = Counter()
        self.build_cards()
        self.build_controls()
        self.build_table()
        self.load_interfaces()

    # row of summary cards: packets, data size, busiest protocol and capture state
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
        self.show_cards()

    # first row: interface, length, filter; second row: start/stop, save and progress
    def build_controls(self):
        options = ctk.CTkFrame(self, fg_color="transparent")
        options.pack(fill="x", padx=16, pady=(12, 0))
        self.interface_menu = ctk.CTkOptionMenu(options, values=[DEFAULT_INTERFACE], width=230)
        self.interface_menu.pack(side="left")
        self.duration_menu = ctk.CTkOptionMenu(options, values=list(DURATIONS), width=120)
        self.duration_menu.pack(side="left", padx=8)
        self.filter_entry = ctk.CTkEntry(options, width=260, placeholder_text="Filter (optional), e.g. tcp port 443")
        self.filter_entry.pack(side="left")
        self.autoscroll = ctk.CTkCheckBox(options, text="Auto-scroll")
        self.autoscroll.select()
        self.autoscroll.pack(side="left", padx=12)

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=12)
        self.capture_button = ctk.CTkButton(actions, text="Start Capture", width=140, height=34, command=self.toggle_capture)
        self.capture_button.pack(side="left")
        self.save_button = ctk.CTkButton(actions, text="Save .pcap", width=110, height=34, state="disabled", command=self.save_capture)
        self.save_button.pack(side="left", padx=8)
        self.progress = ctk.CTkProgressBar(actions)
        self.progress.set(0)
        self.progress_label = ctk.CTkLabel(actions, text="", text_color=MUTED_TEXT, width=280, anchor="w")
        self.progress_label.pack(side="left", padx=12)

    # table of captured packets, one row per packet
    def build_table(self):
        frame, self.table = make_table(self, COLUMNS)
        frame.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.empty_state = make_empty_state(frame, "No capture yet. Choose an interface and click Start Capture.")
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")

    # sets the big value and small detail text of one card
    def set_card(self, key, value, detail=""):
        value_label, detail_label = self.cards[key]
        value_label.configure(text=value)
        detail_label.configure(text=detail)

    # refreshes the cards from the running totals
    def show_cards(self, state="Idle", state_detail=""):
        self.set_card("packets", str(self.shown), "")
        self.set_card("data", format_size(self.total_bytes), "")
        if self.protocols:
            name, count = self.protocols.most_common(1)[0]
            self.set_card("protocol", name, f"{count} packets")
        else:
            self.set_card("protocol", "-", "")
        self.set_card("state", state, state_detail)

    # reads the interface names in the background (scapy import is slow)
    def load_interfaces(self):
        run_in_background(self, list_interfaces, on_done=self.show_interfaces)

    # fills the interface drop-down
    def show_interfaces(self, names):
        self.interface_menu.configure(values=[DEFAULT_INTERFACE] + names)

    # the start button doubles as the stop button while a capture runs
    def toggle_capture(self):
        if self.capturing:
            self.stop_event.set()
            self.capture_button.configure(state="disabled", text="Stopping...")
            return
        self.start_capture()

    # clears the old results and starts capturing in a background thread
    def start_capture(self):
        interface = self.interface_menu.get()
        interface = None if interface == DEFAULT_INTERFACE else interface
        self.duration = DURATIONS[self.duration_menu.get()]
        packet_filter = self.filter_entry.get().strip() or None

        self.reset_results()
        self.capturing = True
        self.stop_event = threading.Event()
        self.started = time.time()
        self.capture_button.configure(text="Stop Capture")
        self.save_button.configure(state="disabled")
        self.show_cards("Capturing")
        self.progress.set(0)
        self.progress.pack(side="left", fill="x", expand=True, padx=(12, 0), before=self.progress_label)
        self.app.set_status("Capturing packets...")
        # arguments: interface, duration, filter, per-packet callback, stop event
        run_in_background(self, capture_packets, interface, self.duration, packet_filter,
                          self.pending.append, self.stop_event,
                          on_done=self.show_capture, on_error=self.show_error)
        self.after(POLL_MS, self.poll)

    # empties the table and the running totals for a new capture
    def reset_results(self):
        self.table.delete(*self.table.get_children())
        self.pending.clear()
        self.packets = []
        self.shown = 0
        self.total_bytes = 0
        self.protocols.clear()
        self.empty_state.configure(text="Waiting for packets...")
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")

    # runs on the gui thread while capturing: moves new packets into the table, updates progress
    def poll(self):
        self.flush()
        if not self.capturing:
            return
        elapsed = time.time() - self.started
        self.progress.set(min(elapsed / self.duration, 1))
        self.progress_label.configure(text=f"Capturing... {int(elapsed)}s of {self.duration}s")
        self.show_cards("Capturing")
        self.after(POLL_MS, self.poll)

    # moves up to BATCH waiting packets from the capture thread into the table
    def flush(self):
        added = 0
        while self.pending and added < BATCH:
            packet = self.pending.popleft()
            self.shown += 1
            self.total_bytes += packet["length"]
            self.protocols[packet["protocol"]] += 1
            self.table.insert("", "end", iid=str(self.shown),
                              values=(self.shown, packet["time"], packet["src"], packet["dst"],
                                      packet["protocol"], packet["length"], packet["info"]))
            added += 1
        if added:
            self.empty_state.place_forget()
            if self.autoscroll.get():
                self.table.see(str(self.shown))

    # capture ended (time ran out, stop was pressed or the packet limit was reached)
    def show_capture(self, packets):
        self.packets = packets
        self.finish_capture()
        # the rest of the packets that were still waiting when the capture stopped
        while self.pending:
            self.flush()
        if packets:
            self.save_button.configure(state="normal")
        else:
            self.empty_state.configure(text="No packets captured. Check the interface, the filter and your admin rights.")
            self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        self.show_cards("Finished", f"{len(packets)} packets")
        self.progress_label.configure(text=f"Captured {len(packets)} packets")
        self.app.set_status(f"Capture finished: {len(packets)} packets")

    # shows a failed capture (no rights, no npcap, bad filter) without crashing the app
    def show_error(self, error):
        self.finish_capture()
        self.show_cards("Failed")
        self.progress_label.configure(text=f"Error: {error}")
        self.empty_state.configure(text=str(error))
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        self.app.set_status("Capture failed")

    # puts the controls back to their idle state
    def finish_capture(self):
        self.capturing = False
        self.capture_button.configure(state="normal", text="Start Capture")
        self.progress.pack_forget()

    # asks where to save the file; imported here so the page loads without a dialog
    def ask_save_path(self):
        from tkinter import filedialog
        name = "capture_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".pcap"
        return filedialog.asksaveasfilename(title="Save capture", defaultextension=".pcap", initialfile=name,
                                            filetypes=[("Packet capture", "*.pcap")])

    # saves the captured packets so they can be opened in wireshark
    def save_capture(self):
        if not self.packets:
            return
        path = self.ask_save_path()
        if not path:
            return
        try:
            saved = save_pcap(self.packets, path)
        except (OSError, ValueError) as error:
            self.app.set_status(f"Saving the capture failed: {error}")
            return
        self.app.set_status(f"Saved {len(self.packets)} packets to {saved}")
