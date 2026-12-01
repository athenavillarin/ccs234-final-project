# sqlite storage, scan history and optional cloud sync
import sqlite3
from contextlib import closing
from pathlib import Path

from utils import config
from utils.device import now_iso

# older scans beyond this count are deleted after each save
MAX_SCANS = 100

# scans: one row per scan
# scan_devices: the devices found in each scan, removed together with their scan
# known_devices: every mac address ever seen, used to spot new devices
SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scanned_at TEXT NOT NULL,
    network TEXT NOT NULL DEFAULT '',
    device_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_devices (
    scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    ip TEXT NOT NULL,
    hostname TEXT NOT NULL DEFAULT '',
    mac TEXT NOT NULL DEFAULT '',
    vendor TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    avg_latency REAL,
    max_latency REAL,
    packet_loss REAL
);
CREATE INDEX IF NOT EXISTS idx_scan_devices_scan ON scan_devices(scan_id);
CREATE TABLE IF NOT EXISTS known_devices (
    mac TEXT PRIMARY KEY,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    last_ip TEXT NOT NULL DEFAULT '',
    hostname TEXT NOT NULL DEFAULT '',
    vendor TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT '',
    trusted INTEGER NOT NULL DEFAULT 0,
    blocked INTEGER NOT NULL DEFAULT 0,
    rate_limit_kbps INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS admin_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    action TEXT NOT NULL,
    mac TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT ''
);
"""

# columns added to known_devices after its first release; applied to old databases
POLICY_COLUMNS = (
    ("label", "TEXT NOT NULL DEFAULT ''"),
    ("trusted", "INTEGER NOT NULL DEFAULT 0"),
    ("blocked", "INTEGER NOT NULL DEFAULT 0"),
    ("rate_limit_kbps", "INTEGER NOT NULL DEFAULT 0"),
)

# database file in use, and whether its tables have been created yet
db_path = config.DB_PATH
db_ready = False


# creates the database file and tables if they do not exist
def init_db(path=None):
    global db_path, db_ready
    if path:
        db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    try:
        connection.executescript(SCHEMA)
        migrate_policy_columns(connection)
    finally:
        connection.close()
    db_ready = True
    return db_path


# adds any missing policy column to a known_devices table from an earlier version
def migrate_policy_columns(connection):
    existing = {row[1] for row in connection.execute("PRAGMA table_info(known_devices)")}
    for name, definition in POLICY_COLUMNS:
        if name not in existing:
            connection.execute(f"ALTER TABLE known_devices ADD COLUMN {name} {definition}")
    connection.commit()


# opens a new connection; each call gets its own because sqlite
# connections cannot be shared between the gui thread and scan threads
def connect():
    if not db_ready:
        init_db()
    connection = sqlite3.connect(db_path, timeout=10)
    connection.row_factory = sqlite3.Row
    # sqlite leaves foreign keys off by default, and cascade deletes need them
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# writes one scan, its devices and the known_devices updates using an open connection
def insert_scan(connection, devices, network):
    scanned_at = now_iso()
    cursor = connection.execute(
        "INSERT INTO scans (scanned_at, network, device_count) VALUES (?, ?, ?)",
        (scanned_at, str(network), len(devices)))
    scan_id = cursor.lastrowid
    connection.executemany(
        "INSERT INTO scan_devices (scan_id, ip, hostname, mac, vendor, status, avg_latency, max_latency, packet_loss)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(scan_id, device["ip"], device.get("hostname", ""), device.get("mac", ""), device.get("vendor", ""),
          device.get("status", ""), device.get("avg_latency"), device.get("max_latency"), device.get("packet_loss"))
         for device in devices])
    # insert macs seen for the first time, refresh the rest; blank names never
    # overwrite known ones (e.g. vendor lookup unavailable while offline)
    connection.executemany(
        "INSERT INTO known_devices (mac, first_seen, last_seen, last_ip, hostname, vendor) VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(mac) DO UPDATE SET last_seen = excluded.last_seen, last_ip = excluded.last_ip,"
        " hostname = CASE WHEN excluded.hostname != '' THEN excluded.hostname ELSE known_devices.hostname END,"
        " vendor = CASE WHEN excluded.vendor != '' THEN excluded.vendor ELSE known_devices.vendor END",
        [(device["mac"], scanned_at, scanned_at, device["ip"], device.get("hostname", ""), device.get("vendor", ""))
         for device in devices if device.get("mac")])
    # keep only the newest scans; their device rows go with them (on delete cascade)
    connection.execute(
        "DELETE FROM scans WHERE id NOT IN (SELECT id FROM scans ORDER BY id DESC LIMIT ?)", (MAX_SCANS,))
    return scan_id


# returns the devices whose mac is not in known_devices yet, using an open connection
def select_new_devices(connection, devices):
    # the very first scan is the baseline, so nothing counts as new yet
    if connection.execute("SELECT 1 FROM known_devices LIMIT 1").fetchone() is None:
        return []
    macs = {device["mac"] for device in devices if device.get("mac")}
    if not macs:
        return []
    placeholders = ", ".join("?" * len(macs))
    known = {row["mac"] for row in connection.execute(
        f"SELECT mac FROM known_devices WHERE mac IN ({placeholders})", tuple(macs))}
    # devices are matched by mac because ips change when dhcp leases renew
    return [device for device in devices if device.get("mac") and device["mac"] not in known]


# saves one scan (timestamp and device list) and returns its id
def save_scan(devices, network=""):
    # closing() closes the connection; the inner "with connection" commits,
    # or rolls everything back if any insert fails
    with closing(connect()) as connection, connection:
        return insert_scan(connection, devices, network)


# returns past scans, newest first
def get_history(limit=MAX_SCANS):
    with closing(connect()) as connection:
        rows = connection.execute(
            "SELECT id, scanned_at, network, device_count FROM scans ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(row) for row in rows]


# returns the devices saved with one scan, in the order they were found
def get_scan_devices(scan_id):
    with closing(connect()) as connection:
        rows = connection.execute(
            "SELECT ip, hostname, mac, vendor, status, avg_latency, max_latency, packet_loss"
            " FROM scan_devices WHERE scan_id = ? ORDER BY rowid", (scan_id,))
        return [dict(row) for row in rows]


# returns devices in the latest scan that were never seen before
def find_new_devices(devices):
    with closing(connect()) as connection:
        return select_new_devices(connection, devices)


# checks a finished scan for new devices, saves it, and returns the new devices
def record_scan(devices, network=""):
    with closing(connect()) as connection, connection:
        # take the write lock before reading, so two saves at once cannot
        # both report the same device as new
        connection.execute("BEGIN IMMEDIATE")
        new_devices = select_new_devices(connection, devices)
        insert_scan(connection, devices, network)
    return new_devices


# ensures a known_devices row exists for a mac, then sets one policy column
def set_policy_field(mac, column, value):
    if not mac:
        return
    now = now_iso()
    with closing(connect()) as connection, connection:
        connection.execute(
            "INSERT OR IGNORE INTO known_devices (mac, first_seen, last_seen) VALUES (?, ?, ?)",
            (mac, now, now))
        connection.execute(f"UPDATE known_devices SET {column} = ? WHERE mac = ?", (value, mac))


# sets the friendly name shown for a device
def set_label(mac, label):
    set_policy_field(mac, "label", label.strip())


# marks a device as whitelisted (trusted) or not
def set_trusted(mac, trusted):
    set_policy_field(mac, "trusted", 1 if trusted else 0)


# marks a device as blocked (connection terminated) or not
def set_blocked(mac, blocked):
    set_policy_field(mac, "blocked", 1 if blocked else 0)


# sets a device's bandwidth cap in kbps; 0 means unlimited
def set_rate_limit(mac, kbps):
    set_policy_field(mac, "rate_limit_kbps", max(0, int(kbps)))


# returns the stored policy for one mac, or safe defaults when it is unknown
def get_policy(mac):
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT label, trusted, blocked, rate_limit_kbps FROM known_devices WHERE mac = ?",
            (mac,)).fetchone()
    if row is None:
        return {"label": "", "trusted": 0, "blocked": 0, "rate_limit_kbps": 0}
    return dict(row)


# returns {mac: policy} for every known device, for merging into scan results
def get_all_policies():
    with closing(connect()) as connection:
        rows = connection.execute(
            "SELECT mac, label, trusted, blocked, rate_limit_kbps FROM known_devices")
        return {row["mac"]: dict(row) for row in rows}


# records an admin action (block, rename, limit, ...) for the audit log
def log_action(action, mac="", ip="", detail=""):
    with closing(connect()) as connection, connection:
        connection.execute(
            "INSERT INTO admin_actions (at, action, mac, ip, detail) VALUES (?, ?, ?, ?, ?)",
            (now_iso(), action, mac, ip, detail))


# returns recent admin actions, newest first
def get_actions(limit=200):
    with closing(connect()) as connection:
        rows = connection.execute(
            "SELECT at, action, mac, ip, detail FROM admin_actions ORDER BY id DESC LIMIT ?",
            (limit,))
        return [dict(row) for row in rows]
