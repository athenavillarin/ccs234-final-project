# Network Map page: the router in the center with each device connected around it
import math
import tkinter as tk
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageTk

from core import discovery
from gui.tabs.base_tab import BaseTab
from gui.widgets import CARD_BG, MUTED_TEXT, make_card, pick
from gui.worker import run_in_background
from services import db

# device icons (Material Design Icons, Apache-2.0) tinted to the status color at runtime
ICON_DIR = Path(__file__).resolve().parents[1] / "assets" / "icons"

# node fill colors by state; chosen to read on both light and dark canvases
COLOR_ROUTER = "#1F6AA5"
COLOR_TRUSTED = "#2E9E5B"
COLOR_UNTRUSTED = "#E0A106"
COLOR_BLOCKED = "#C0392B"
COLOR_DOWN = "#8A8F96"

NODE_RADIUS = 24
ROUTER_RADIUS = 30

# vendor/hostname hints that mark a device as a phone rather than a computer
PHONE_HINTS = ("iphone", "ipad", "samsung", "galaxy", "xiaomi", "redmi", "huawei", "honor",
               "oppo", "vivo", "oneplus", "realme", "pixel", "android", "mobile", "infinix", "tecno", "nokia")
# hostname/vendor hints that mark a device as a laptop
LAPTOP_HINTS = ("macbook", "laptop", "notebook", "thinkpad", "ideapad", "vivobook", "zenbook",
                "latitude", "inspiron", "probook", "elitebook")

# (color, meaning) pairs drawn in the legend
LEGEND = (
    (COLOR_ROUTER, "Router"),
    (COLOR_TRUSTED, "Trusted"),
    (COLOR_UNTRUSTED, "Unrecognized"),
    (COLOR_BLOCKED, "Blocked"),
    (COLOR_DOWN, "Offline"),
)


# draws the local network as a star: gateway at the center, devices on a ring
class MapTab(BaseTab):
    title = "Network Map"
    description = "Devices connected to your router"

    # sets up the canvas and loads the gateway, then draws whatever is known so far
    def build(self):
        self.devices = list(self.app.devices)
        self.policies = {}
        self.network_info = self.app.network_info
        # maps a drawn node's id to its device dict for click handling
        self.node_hits = []
        # cached icon alpha masks per kind, and tinted PhotoImages per (kind, color, size)
        self.icon_masks = {}
        self.icon_cache = {}
        self.build_canvas()
        if self.network_info is None:
            run_in_background(self, discovery.get_network_info,
                              on_done=self.app.set_network_info, on_error=lambda _e: None)
        self.refresh_policies()

    # a full-bleed canvas inside a card that redraws when resized
    def build_canvas(self):
        frame = make_card(self)
        frame.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.canvas = tk.Canvas(frame, highlightthickness=0, bd=0, bg=pick(CARD_BG))
        self.canvas.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas.bind("<Configure>", lambda _e: self.draw())
        self.canvas.bind("<Button-1>", self.on_click)

    # the friendly name to show: saved label, else hostname, else ip
    def display_name(self, device):
        policy = self.policies.get(device.get("mac"), {})
        return policy.get("label") or device.get("hostname") or device["ip"]

    # node color from the device status and its saved policy
    def node_color(self, device):
        policy = self.policies.get(device.get("mac"), {})
        if policy.get("blocked"):
            return COLOR_BLOCKED
        if device.get("status") != "up":
            return COLOR_DOWN
        return COLOR_TRUSTED if policy.get("trusted") else COLOR_UNTRUSTED

    # loads saved labels/flags in the background, then redraws
    def refresh_policies(self):
        run_in_background(self, db.get_all_policies, on_done=self.on_policies, on_error=lambda _e: None)

    def on_policies(self, policies):
        self.policies = policies
        self.draw()

    # new scan results arrived from the app
    def on_devices_updated(self, devices):
        self.devices = list(devices)
        self.refresh_policies()

    # the gateway/network details arrived
    def on_network_info(self, info):
        self.network_info = info
        self.draw()

    # called by the admin tab after a policy or block change, to repaint
    def on_policy_changed(self):
        self.refresh_policies()

    # redraws the whole star layout from the current devices and policies
    def draw(self):
        canvas = self.canvas
        canvas.delete("all")
        self.node_hits = []
        canvas.configure(bg=pick(CARD_BG))
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width < 50 or height < 50:
            return
        text_color = pick(MUTED_TEXT)
        center_x, center_y = width / 2, height / 2

        gateway = (self.network_info or {}).get("gateway") or "Router"
        # devices other than the router itself sit on the ring
        ring = [d for d in self.devices if d["ip"] != gateway]
        self.draw_legend(canvas, text_color)

        if not ring:
            canvas.create_text(center_x, center_y + 70, text="No devices yet. Run a scan in Discovery.",
                               fill=text_color, font=("Segoe UI", 12))

        radius = max(90, min(center_x, center_y) - 90)
        for index, device in enumerate(ring):
            angle = 2 * math.pi * index / len(ring) - math.pi / 2
            node_x = center_x + radius * math.cos(angle)
            node_y = center_y + radius * math.sin(angle)
            self.draw_link(canvas, center_x, center_y, node_x, node_y, device)
            self.draw_node(canvas, node_x, node_y, NODE_RADIUS, self.node_color(device),
                           self.display_name(device), device["ip"], text_color, device, self.device_kind(device))

        # router drawn last so it sits on top of the links
        self.draw_node(canvas, center_x, center_y, ROUTER_RADIUS, COLOR_ROUTER,
                       "Router", gateway, text_color, None, "router")

    # a connecting line, dashed and red when the device is blocked
    def draw_link(self, canvas, x1, y1, x2, y2, device):
        blocked = self.policies.get(device.get("mac"), {}).get("blocked")
        canvas.create_line(x1, y1, x2, y2, fill=COLOR_BLOCKED if blocked else pick(("#C2CAD3", "#3A3B3E")),
                           width=2, dash=(4, 3) if blocked else None)

    # guesses the device type from its vendor and hostname for icon choice
    def device_kind(self, device):
        text = f"{device.get('vendor', '')} {device.get('hostname', '')}".lower()
        if any(hint in text for hint in LAPTOP_HINTS):
            return "laptop"
        if any(hint in text for hint in PHONE_HINTS):
            return "phone"
        return "pc"

    # loads an icon's alpha mask once; returns None when the file is missing or unreadable
    def load_mask(self, kind):
        if kind not in self.icon_masks:
            try:
                self.icon_masks[kind] = Image.open(ICON_DIR / f"{kind}.png").convert("RGBA").split()[3]
            except Exception:
                self.icon_masks[kind] = None
        return self.icon_masks[kind]

    # returns a PhotoImage of the icon filled with the status color at the given box size
    def icon_image(self, kind, color, box):
        key = (kind, color, box)
        if key in self.icon_cache:
            return self.icon_cache[key]
        mask = self.load_mask(kind)
        if mask is None:
            return None
        rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
        tinted = Image.new("RGBA", (box, box), rgb + (0,))
        tinted.putalpha(mask.resize((box, box), Image.LANCZOS))
        photo = ImageTk.PhotoImage(tinted)
        self.icon_cache[key] = photo
        return photo

    # draws a device icon with the name above and the ip below; records its hit area
    def draw_node(self, canvas, x, y, size, color, name, subtitle, text_color, device, kind):
        photo = self.icon_image(kind, color, int(size * 2.2))
        if photo is not None:
            canvas.create_image(x, y, image=photo)
        else:
            canvas.create_oval(x - size, y - size, x + size, y + size, fill=color, outline="")
        label = name if len(name) <= 16 else name[:15] + "…"
        canvas.create_text(x, y - size - 16, text=label, fill=text_color, font=("Segoe UI", 10, "bold"))
        canvas.create_text(x, y + size + 16, text=subtitle, fill=text_color, font=("Segoe UI", 9))
        if device is not None:
            self.node_hits.append((x, y, size * 1.2, device))

    # small color-key in the top-left corner
    def draw_legend(self, canvas, text_color):
        x, y = 14, 14
        for color, meaning in LEGEND:
            canvas.create_oval(x, y, x + 12, y + 12, fill=color, outline="")
            canvas.create_text(x + 18, y + 6, text=meaning, fill=text_color, anchor="w", font=("Segoe UI", 9))
            y += 20

    # opens a details popup for the device whose node was clicked
    def on_click(self, event):
        for x, y, r, device in self.node_hits:
            if (event.x - x) ** 2 + (event.y - y) ** 2 <= r * r:
                self.show_details(device)
                return

    # a small window with the device's details and, for admins, a Manage button
    def show_details(self, device):
        policy = self.policies.get(device.get("mac"), {})
        popup = ctk.CTkToplevel(self)
        popup.title(self.display_name(device))
        popup.geometry("320x260")
        popup.transient(self.winfo_toplevel())
        card = make_card(popup)
        card.pack(fill="both", expand=True, padx=12, pady=12)
        rows = [
            ("Name", self.display_name(device)),
            ("IP address", device["ip"]),
            ("MAC", device.get("mac") or "-"),
            ("Vendor", device.get("vendor") or "-"),
            ("Status", (device.get("status") or "").upper()),
            ("Whitelisted", "Yes" if policy.get("trusted") else "No"),
            ("Blocked", "Yes" if policy.get("blocked") else "No"),
        ]
        for label, value in rows:
            line = ctk.CTkFrame(card, fg_color="transparent")
            line.pack(fill="x", padx=12, pady=2)
            ctk.CTkLabel(line, text=label, text_color=MUTED_TEXT, width=100, anchor="w").pack(side="left")
            ctk.CTkLabel(line, text=value, anchor="w").pack(side="left")
        # admins can jump straight to managing this device, if the control page is present
        if self.app.role == "admin" and hasattr(self.app, "manage_device"):
            ctk.CTkButton(card, text="Manage device",
                          command=lambda: (popup.destroy(), self.app.manage_device(device))).pack(pady=10)
