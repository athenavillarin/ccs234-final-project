# Admin page: manage devices found on the network (rename, whitelist, terminate, limit)
import customtkinter as ctk

from core import discovery
from core.enforce import Enforcer, EnforcementError
from gui.tabs.base_tab import BaseTab
from gui.widgets import CARD_BG, MUTED_TEXT, WARNING_TEXT, make_empty_state, make_table, pick
from gui.worker import run_in_background
from services import db

# (column key, heading, width) for the managed-device table
COLUMNS = (
    ("name", "Name", 170),
    ("ip", "IP Address", 120),
    ("mac", "MAC Address", 140),
    ("status", "Status", 70),
    ("trusted", "Whitelist", 80),
    ("blocked", "Blocked", 80),
    ("limit", "Limit", 90),
)

# (column key, heading, width) for the recent-actions log
LOG_COLUMNS = (
    ("at", "Time", 160),
    ("action", "Action", 110),
    ("detail", "Detail", 320),
)

# button colors that mark a whitelisted, blocked or limited device
TRUSTED_COLOR = "#2E9E5B"
BLOCKED_COLOR = "#C0392B"
LIMITED_COLOR = "#E0A106"


# admin-only page that lists devices and applies policy and enforcement to them
class AdminTab(BaseTab):
    title = "Admin"
    description = "Manage, whitelist, terminate or limit devices"
    admin_only = True

    # builds the action bar, device table and action log, then fills them
    def build(self):
        self.policies = {}
        self.row_devices = {}
        self.scanning = False
        # ips blocked by whitelist enforcement, so they can be released when it is turned off
        self.enforced_ips = set()
        self.enforce_busy = False
        self.build_actions()
        self.build_table()
        self.build_log()
        self.refresh()
        # the admin console has no discovery page, so it loads the network details itself
        run_in_background(self, discovery.get_network_info, on_done=self.app.set_network_info,
                          on_error=lambda _e: None)

    # scan and rename, then the buttons that act on the selected device
    def build_actions(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 10))
        self.scan_button = ctk.CTkButton(row, text="Scan network", width=110, command=self.start_scan)
        self.scan_button.pack(side="left", padx=(0, 12))
        ctk.CTkButton(row, text="Rename", width=96, command=self.rename_selected).pack(side="left", padx=(0, 6))
        self.whitelist_button = ctk.CTkButton(row, text="Whitelist", width=110, command=self.on_whitelist)
        self.whitelist_button.pack(side="left", padx=(0, 6))
        self.block_button = ctk.CTkButton(row, text="Block", width=110, command=self.on_block)
        self.block_button.pack(side="left", padx=(0, 6))
        self.limit_button = ctk.CTkButton(row, text="Limit", width=140, command=self.on_limit)
        self.limit_button.pack(side="left", padx=(0, 6))
        self.enforce_switch = ctk.CTkSwitch(row, text="Enforce whitelist", command=self.toggle_enforcement)
        self.enforce_switch.pack(side="left", padx=(12, 6))
        self.message = ctk.CTkLabel(row, text="", text_color=MUTED_TEXT, anchor="w")
        self.message.pack(side="left", padx=10)
        # the normal button color, kept so an active button can be reset
        self.default_button_color = self.block_button.cget("fg_color")

    # scans the network in the background so the admin can manage the devices it finds
    def start_scan(self):
        if self.scanning:
            return
        self.scanning = True
        self.scan_button.configure(state="disabled", text="Scanning...")
        self.show_message("Scanning network...")
        network = self.app.network_info["network"] if self.app.network_info else None
        run_in_background(self, discovery.scan_network, network,
                          on_done=self.scan_done, on_error=self.scan_failed)

    # shares the scan results, stores them, and refreshes the table
    def scan_done(self, result):
        devices, method = result
        self.finish_scan()
        self.app.set_scan_method(method)
        self.app.update_devices(devices)
        network = str(self.app.network_info["network"]) if self.app.network_info else ""
        run_in_background(self, db.record_scan, devices, network,
                          on_done=self.scan_saved, on_error=lambda _e: None)
        self.show_message(f"Found {len(devices)} devices ({method})")

    # notes any new devices once the scan is stored
    def scan_saved(self, new_devices):
        self.refresh()
        if new_devices:
            plural = "" if len(new_devices) == 1 else "s"
            self.show_message(f"{len(new_devices)} new device{plural} found")
        # a scan can surface devices that the active whitelist should block
        if self.enforcing():
            self.apply_whitelist_enforcement()

    # shows a failed scan without crashing the console
    def scan_failed(self, error):
        self.finish_scan()
        self.show_message(f"Scan failed: {error}", warn=True)

    # re-enables the scan button after a scan ends
    def finish_scan(self):
        self.scanning = False
        self.scan_button.configure(state="normal", text="Scan network")

    # table of devices from the latest scan
    def build_table(self):
        frame, self.table = make_table(self, COLUMNS, height=10)
        frame.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        self.empty_state = make_empty_state(frame, "No devices yet. Run a scan in Discovery.")
        self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        self.table.bind("<<TreeviewSelect>>", lambda _e: self.refresh_action_buttons())

    # compact log of recent admin actions
    def build_log(self):
        ctk.CTkLabel(self, text="Recent actions", font=ctk.CTkFont(size=14, weight="bold")).pack(
            anchor="w", padx=16)
        frame, self.log_table = make_table(self, LOG_COLUMNS, height=5)
        frame.pack(fill="x", padx=16, pady=(4, 12))

    # the shared enforcer, built on first use; raises EnforcementError if unavailable
    def enforcer(self):
        if self.app.enforcer is not None:
            return self.app.enforcer
        ok, reason = Enforcer.available()
        if not ok:
            raise EnforcementError(reason)
        if not self.app.network_info:
            raise EnforcementError("Network details are still loading; try again in a moment.")
        self.app.enforcer = Enforcer.from_network_info(self.app.network_info)
        return self.app.enforcer

    # returns the selected device dict, or shows a hint and returns None
    def selected(self):
        selection = self.table.selection()
        if not selection:
            self.show_message("Select a device first.")
            return None
        return self.row_devices.get(selection[0])

    # shows an info or error line next to the action buttons
    def show_message(self, text, warn=False):
        self.message.configure(text=text, text_color=WARNING_TEXT if warn else MUTED_TEXT)

    # reloads policies, then repaints the device table and the action log
    def refresh(self):
        run_in_background(self, db.get_all_policies, on_done=self.on_policies, on_error=lambda _e: None)
        run_in_background(self, db.get_actions, on_done=self.fill_log, on_error=lambda _e: None)

    def on_policies(self, policies):
        self.policies = policies
        self.fill_table()

    # new scan results arrived from the app
    def on_devices_updated(self, _devices):
        self.refresh()

    # fills the device table from the app's latest devices merged with saved policy
    def fill_table(self):
        selected = self.table.selection()
        self.table.delete(*self.table.get_children())
        self.row_devices = {}
        for device in self.app.devices:
            policy = self.policies.get(device.get("mac"), {})
            name = policy.get("label") or device.get("hostname") or "-"
            limit = policy.get("rate_limit_kbps") or 0
            values = (name, device["ip"], device.get("mac") or "-", (device.get("status") or "").upper(),
                      "Yes" if policy.get("trusted") else "-", "Yes" if policy.get("blocked") else "-",
                      f"{limit} kbps" if limit else "-")
            self.table.insert("", "end", iid=device["ip"], values=values)
            self.row_devices[device["ip"]] = device
        if self.row_devices:
            self.empty_state.place_forget()
            if selected and self.table.exists(selected[0]):
                self.table.selection_set(selected[0])
        else:
            self.empty_state.place(relx=0.5, rely=0.5, anchor="center")
        self.refresh_action_buttons()

    # updates the whitelist, block and limit buttons to show the selected device's state
    def refresh_action_buttons(self):
        selection = self.table.selection()
        device = self.row_devices.get(selection[0]) if selection else None
        policy = self.policies.get(device.get("mac"), {}) if device else {}
        trusted = policy.get("trusted")
        blocked = policy.get("blocked")
        limit = policy.get("rate_limit_kbps") or 0
        self.whitelist_button.configure(text="Whitelisted" if trusted else "Whitelist",
                                        fg_color=TRUSTED_COLOR if trusted else self.default_button_color)
        self.block_button.configure(text="Blocked" if blocked else "Block",
                                    fg_color=BLOCKED_COLOR if blocked else self.default_button_color)
        self.limit_button.configure(text=f"Limited ({limit} kbps)" if limit else "Limit",
                                    fg_color=LIMITED_COLOR if limit else self.default_button_color)

    # shows a small dropdown of follow-up actions just below a button
    def popup_menu(self, button, items):
        from tkinter import Menu
        menu = Menu(self, tearoff=0, bd=0, relief="flat", font=("Segoe UI", 10),
                    bg=pick(CARD_BG), fg=pick(MUTED_TEXT),
                    activebackground="#1F6AA5", activeforeground="#FFFFFF")
        for text, command in items:
            menu.add_command(label=text, command=command)
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    # fills the recent-actions log, newest first
    def fill_log(self, actions):
        self.log_table.delete(*self.log_table.get_children())
        for entry in actions:
            detail = entry["detail"] or entry.get("ip") or entry.get("mac") or ""
            self.log_table.insert("", "end", values=(entry["at"].replace("T", " "), entry["action"], detail))

    # opened from the map's device popup: show this tab and select the device
    def focus_device(self, device):
        if self.table.exists(device["ip"]):
            self.table.selection_set(device["ip"])
            self.table.see(device["ip"])

    # --- actions -----------------------------------------------------------

    # renames the selected device and stores the friendly name by mac
    def rename_selected(self):
        device = self.selected()
        if not device:
            return
        if not device.get("mac"):
            return self.show_message("This device has no MAC address to name.", warn=True)
        dialog = ctk.CTkInputDialog(text=f"Name for {device['ip']}:", title="Rename device")
        name = dialog.get_input()
        if name is None:
            return
        db.set_label(device["mac"], name)
        db.log_action("rename", device["mac"], device["ip"], f"named '{name.strip()}'")
        self.after_change(f"Renamed {device['ip']}")

    # whitelists the device, or offers to remove it when it is already whitelisted
    def on_whitelist(self):
        device = self.selected()
        if not device or not self.require_mac(device):
            return
        if self.policies.get(device["mac"], {}).get("trusted"):
            self.popup_menu(self.whitelist_button,
                            [("Remove", lambda: self.set_whitelist(device, False))])
        else:
            self.set_whitelist(device, True)

    # stores the whitelist flag by mac and refreshes the views
    def set_whitelist(self, device, trusted):
        db.set_trusted(device["mac"], trusted)
        db.log_action("whitelist", device["mac"], device["ip"], "added" if trusted else "removed")
        # with enforcement on, a trust change means this device must be blocked or released
        if self.enforcing():
            self.apply_whitelist_enforcement()
        else:
            self.after_change(f"{'Whitelisted' if trusted else 'Un-whitelisted'} {device['ip']}")

    # blocks the device, or offers to unblock it when it is already blocked
    def on_block(self):
        device = self.selected()
        if not device or not self.require_mac(device):
            return
        if self.policies.get(device["mac"], {}).get("blocked"):
            self.popup_menu(self.block_button, [("Unblock", lambda: self.do_unblock(device))])
        else:
            self.run_enforcement(device, "block",
                                 lambda enf: enf.block(device["ip"], device["mac"]),
                                 set_blocked=True, note="connection terminated")

    # restores a blocked device
    def do_unblock(self, device):
        self.run_enforcement(device, "unblock",
                             lambda enf: enf.restore(device["ip"]),
                             set_blocked=False, set_limit=0, note="connection restored")

    # limits the device, or offers to change or clear the limit when one is set
    def on_limit(self):
        device = self.selected()
        if not device or not self.require_mac(device):
            return
        if self.policies.get(device["mac"], {}).get("rate_limit_kbps"):
            self.popup_menu(self.limit_button,
                            [("Change limit...", lambda: self.prompt_limit(device)),
                             ("Clear limit", lambda: self.do_clear_limit(device))])
        else:
            self.prompt_limit(device)

    # asks for a bandwidth cap in kbps and applies it
    def prompt_limit(self, device):
        dialog = ctk.CTkInputDialog(text=f"Bandwidth limit for {device['ip']} (kbps):", title="Limit bandwidth")
        raw = dialog.get_input()
        if raw is None:
            return
        try:
            kbps = int(raw)
            if kbps <= 0:
                raise ValueError
        except ValueError:
            return self.show_message("Enter a positive number of kbps.", warn=True)
        self.run_enforcement(device, "limit",
                             lambda enf: enf.limit(device["ip"], device["mac"], kbps),
                             set_limit=kbps, note=f"limited to {kbps} kbps")

    # removes a bandwidth limit and stops throttling the device
    def do_clear_limit(self, device):
        self.run_enforcement(device, "clear limit",
                             lambda enf: enf.restore(device["ip"]),
                             set_limit=0, note="limit cleared")

    # --- whitelist enforcement ---------------------------------------------

    # True while the enforce-whitelist switch is on
    def enforcing(self):
        return bool(self.enforce_switch.get())

    # blocks everything not whitelisted when turned on, releases those blocks when turned off
    def toggle_enforcement(self):
        if self.enforcing():
            self.apply_whitelist_enforcement()
        else:
            self.stop_whitelist_enforcement()

    # blocks each non-whitelisted device and releases any that became whitelisted
    def apply_whitelist_enforcement(self):
        if self.enforce_busy:
            return
        try:
            enforcer = self.enforcer()
        except EnforcementError as error:
            self.enforce_switch.deselect()
            return self.show_message(str(error), warn=True)
        self.enforce_busy = True
        self.show_message("Applying whitelist...")
        run_in_background(self, self.enforce_work, enforcer,
                          on_done=self.enforce_done, on_error=self.enforce_error)

    # blocks non-whitelisted devices and frees whitelisted ones, using fresh policy from the db
    def enforce_work(self, enforcer):
        policies = db.get_all_policies()
        blocked = 0
        for device in list(self.app.devices):
            ip, mac = device["ip"], device.get("mac")
            if not mac:
                continue
            policy = policies.get(mac, {})
            if policy.get("trusted"):
                if ip in self.enforced_ips:
                    enforcer.restore(ip)
                    db.set_blocked(mac, False)
                    self.enforced_ips.discard(ip)
                continue
            if ip in self.enforced_ips or policy.get("blocked"):
                continue
            try:
                enforcer.block(ip, mac)
            except EnforcementError:
                continue
            db.set_blocked(mac, True)
            db.log_action("whitelist-block", mac, ip, "blocked, not whitelisted")
            self.enforced_ips.add(ip)
            blocked += 1
        return blocked

    def enforce_done(self, blocked):
        self.enforce_busy = False
        self.after_change(f"Whitelist on: {len(self.enforced_ips)} blocked")

    def enforce_error(self, error):
        self.enforce_busy = False
        self.show_message(f"Enforcement failed: {error}", warn=True)

    # releases every device blocked by enforcement and clears the switch state
    def stop_whitelist_enforcement(self):
        run_in_background(self, self.clear_enforcement,
                          on_done=lambda _r: self.after_change("Whitelist enforcement off"),
                          on_error=self.enforce_error)

    # restores the enforcement blocks and clears their blocked flag; safe to call on shutdown
    def clear_enforcement(self):
        enforcer = self.app.enforcer
        for ip in list(self.enforced_ips):
            if enforcer is not None:
                enforcer.restore(ip)
            device = self.row_devices.get(ip)
            mac = device.get("mac") if device else None
            if mac:
                db.set_blocked(mac, False)
        self.enforced_ips.clear()

    # --- helpers -----------------------------------------------------------

    # shows a warning and returns False when a device has no usable mac
    def require_mac(self, device):
        if device.get("mac"):
            return True
        self.show_message("This device has no MAC address; it cannot be managed.", warn=True)
        return False

    # runs a network action in the background, then updates policy, log and views
    def run_enforcement(self, device, action, call, set_blocked=None, set_limit=None, note=""):
        self.show_message(f"Applying {action} to {device['ip']}...")

        def work():
            call(self.enforcer())

        def done(_result):
            if set_blocked is not None:
                db.set_blocked(device["mac"], set_blocked)
            if set_limit is not None:
                db.set_rate_limit(device["mac"], set_limit)
            db.log_action(action, device["mac"], device["ip"], note)
            self.after_change(f"{action.capitalize()} applied to {device['ip']}")

        def failed(error):
            self.show_message(f"{action.capitalize()} failed: {error}", warn=True)

        run_in_background(self, work, on_done=done, on_error=failed)

    # refreshes this tab and the map after any change, and shows a status line
    def after_change(self, message):
        self.refresh()
        self.app.broadcast("on_policy_changed")
        self.show_message(message)
