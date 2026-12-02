# main application window: sidebar navigation, page area and status bar
import customtkinter as ctk

from gui.login import LoginFrame
from gui.tabs import GROUPS
from gui.widgets import CARD_BG, MUTED_TEXT, PAGE_BG, SIDEBAR_BG, WARNING_TEXT, make_card
from utils.system import is_admin

# sidebar button colors (light, dark); the selected page gets a soft blue highlight
NAV_TEXT = ("#1A1A1A", "#E6E6E6")
NAV_HOVER = ("#DCE2EA", "#303136")
NAV_SELECTED = ("#D6E4F5", "#1F6AA5")
NAV_SELECTED_TEXT = ("#0F4C81", "#FFFFFF")


# top-level window that hosts every feature page and shared scan state
class App(ctk.CTk):
    # sets up the window, shared state, sidebar, pages and status bar
    def __init__(self):
        super().__init__()
        self.title("Network Monitoring and Performance Analysis System")
        self.geometry("1150x720")
        self.minsize(950, 600)
        self.configure(fg_color=PAGE_BG)

        # latest device list and network details shared between pages
        self.devices = []
        self.network_info = None
        self.tabs = {}
        self.nav_buttons = {}
        self.current_tab = None
        # role of the signed-in user: "admin" sees the control page, "user" is read-only
        self.role = None
        self.admin = is_admin()
        # shared enforcer, created by the admin page the first time a device is managed
        self.enforcer = None

        # sign in first; the main window is built once a role is chosen
        self.login_frame = LoginFrame(self, self.on_login)
        self.login_frame.pack(fill="both", expand=True)

    # replaces the login screen with the main window for the chosen role
    def on_login(self, role):
        self.role = role
        self.login_frame.destroy()
        # column 0 is the sidebar, column 1 holds the page above the status bar
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.build_sidebar()
        self.build_pages()
        self.build_status_bar()
        self.show_tab(self.visible_groups()[0][1][0].title)
        # heal poisoned arp caches and stop the monitor before the window closes
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # restores every enforced device and stops the monitor, then closes the window
    def on_close(self):
        self.clear_whitelist_enforcement()
        if self.enforcer is not None:
            self.enforcer.restore_all()
        self._on_close()

    # drops any whitelist-enforcement blocks so no device stays marked blocked after this session
    def clear_whitelist_enforcement(self):
        admin = self.tabs.get("Admin")
        if admin is not None and hasattr(admin, "clear_enforcement"):
            admin.clear_enforcement()

    # opens the admin page focused on a device (used by the map's device popup)
    def manage_device(self, device):
        if self.role != "admin" or "Admin" not in self.tabs:
            return
        self.show_tab("Admin")
        self.tabs["Admin"].focus_device(device)

    # ends the session: stops any enforcement, tears down the window and shows the login again
    def logout(self):
        self.clear_whitelist_enforcement()
        if self.enforcer is not None:
            self.enforcer.restore_all()
            self.enforcer = None
        for child in self.winfo_children():
            child.destroy()
        self.tabs = {}
        self.nav_buttons = {}
        self.current_tab = None
        self.role = None
        self.login_frame = LoginFrame(self, self.on_login)
        self.login_frame.pack(fill="both", expand=True)

    # the pages this role sees: admin gets only the control page, the viewer gets everything else
    def visible_groups(self):
        groups = []
        for group, tab_classes in GROUPS:
            if self.role == "admin":
                allowed = [tc for tc in tab_classes if getattr(tc, "admin_only", False)]
            else:
                allowed = [tc for tc in tab_classes if not getattr(tc, "admin_only", False)]
            if allowed:
                groups.append((group, allowed))
        return groups

    # app name, a scrolling list of pages, and the session button pinned to the bottom
    def build_sidebar(self):
        sidebar = ctk.CTkFrame(self, width=210, corner_radius=0, fg_color=SIDEBAR_BG)
        sidebar.grid(row=0, column=0, rowspan=2, sticky="ns")
        # keep the fixed width instead of shrinking to its contents
        sidebar.grid_propagate(False)
        sidebar.pack_propagate(False)

        header = ctk.CTkFrame(sidebar, fg_color="transparent")
        header.pack(fill="x")
        ctk.CTkLabel(header, text="Network Monitor", font=ctk.CTkFont(size=17, weight="bold"),
                     anchor="w").pack(fill="x", padx=20, pady=(20, 0))
        ctk.CTkLabel(header, text="Performance Analysis System", text_color=MUTED_TEXT,
                     font=ctk.CTkFont(size=12), anchor="w").pack(fill="x", padx=20, pady=(0, 8))

        # a viewer can jump straight to the admin login, an admin can log out; pinned so it
        # stays reachable no matter how many pages the list holds
        button_text = "Log out" if self.role == "admin" else "Admin login"
        ctk.CTkButton(sidebar, text=button_text, height=32, corner_radius=6, fg_color="transparent",
                      border_width=1, hover_color=NAV_HOVER, text_color=NAV_TEXT,
                      command=self.logout).pack(side="bottom", fill="x", padx=12, pady=12)

        nav = ctk.CTkScrollableFrame(sidebar, fg_color="transparent")
        nav.pack(side="top", fill="both", expand=True)
        for group, tab_classes in self.visible_groups():
            ctk.CTkLabel(nav, text=group.upper(), text_color=MUTED_TEXT, anchor="w",
                         font=ctk.CTkFont(size=11, weight="bold")).pack(fill="x", padx=8, pady=(14, 2))
            for tab_class in tab_classes:
                title = tab_class.title
                button = ctk.CTkButton(nav, text=title, anchor="w", height=34, corner_radius=6,
                                       fg_color="transparent", hover_color=NAV_HOVER, text_color=NAV_TEXT,
                                       font=ctk.CTkFont(size=13), command=lambda t=title: self.show_tab(t))
                button.pack(fill="x", padx=4, pady=1)
                self.nav_buttons[title] = button

    # creates every page up front so scans keep running while another page is shown
    def build_pages(self):
        self.page_area = ctk.CTkFrame(self, fg_color="transparent")
        self.page_area.grid(row=0, column=1, sticky="nsew", padx=12, pady=(12, 0))
        for _group, tab_classes in self.visible_groups():
            for tab_class in tab_classes:
                self.tabs[tab_class.title] = tab_class(self.page_area, self)

    # hides the current page, shows the chosen one and highlights its sidebar button
    def show_tab(self, title):
        if self.current_tab:
            self.tabs[self.current_tab].pack_forget()
            self.nav_buttons[self.current_tab].configure(fg_color="transparent", hover_color=NAV_HOVER,
                                                         text_color=NAV_TEXT)
        self.tabs[title].pack(fill="both", expand=True)
        self.nav_buttons[title].configure(fg_color=NAV_SELECTED, hover_color=NAV_SELECTED,
                                          text_color=NAV_SELECTED_TEXT)
        self.current_tab = title

    # bottom bar: status messages on the left, admin rights and last scan method on the right
    def build_status_bar(self):
        bar = make_card(self, height=34)
        bar.grid(row=1, column=1, sticky="ew", padx=12, pady=12)
        self.status_label = ctk.CTkLabel(bar, text="Ready", fg_color=CARD_BG)
        self.status_label.pack(side="left", padx=12, pady=4)
        self.scan_mode_label = ctk.CTkLabel(bar, text="", text_color=MUTED_TEXT, fg_color=CARD_BG)
        self.scan_mode_label.pack(side="right", padx=12, pady=4)
        self.set_scan_method(None)

    # shows which discovery method the last scan used; the ping sweep is flagged as limited
    def set_scan_method(self, method):
        role_text = "Admin" if self.role == "admin" else "Viewer"
        admin_text = f"{role_text}  ·  {'Rights: yes' if self.admin else 'Rights: no'}"
        if method is None:
            self.scan_mode_label.configure(text=f"{admin_text}  ·  Not scanned yet", text_color=MUTED_TEXT)
        elif method == "ping sweep":
            self.scan_mode_label.configure(
                text=f"{admin_text}  ·  Last scan: ping sweep (limited, run as admin with Npcap for ARP)",
                text_color=WARNING_TEXT)
        else:
            self.scan_mode_label.configure(text=f"{admin_text}  ·  Last scan: {method}", text_color=MUTED_TEXT)

    # stores the latest scan results and passes them to pages that define on_devices_updated
    def update_devices(self, devices):
        self.devices = devices
        self.broadcast("on_devices_updated", devices)

    # stores the detected network details (local ip, gateway, range) for pages like the map
    def set_network_info(self, info):
        self.network_info = info
        self.broadcast("on_network_info", info)

    # calls method_name(*args) on every page that defines it
    def broadcast(self, method_name, *args):
        for tab in self.tabs.values():
            handler = getattr(tab, method_name, None)
            if handler:
                handler(*args)

    # updates the status bar message; safe to call from the gui thread only
    def set_status(self, text):
        self.status_label.configure(text=text)

    # stops any active background monitor thread before closing the window
    def _on_close(self):
        monitor_tab = self.tabs.get("Monitor")
        monitor = getattr(monitor_tab, "monitor", None) if monitor_tab else None
        if monitor is not None:
            monitor_tab.monitor = None
            try:
                monitor.stop()
            except Exception:
                pass
        self.destroy()
