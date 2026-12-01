# real-time monitoring loop that pings devices on an interval
import threading
from datetime import datetime

from core.ping import ping_devices
from core.stats import summarize

# echo requests per device each cycle; fewer than a full test so live polling stays quick
LIVE_PING_COUNT = 2


# runs periodic pings in a background thread and reports results via callback
# note: on_update runs on the monitor thread, so gui code must hand it to the
# gui thread (e.g. widget.after(0, ...)) before touching widgets
class Monitor:
    # stores the devices, interval in seconds and result callback
    def __init__(self, devices, interval=5, on_update=None, count=LIVE_PING_COUNT):
        self.devices = devices
        self.interval = interval
        self.on_update = on_update
        self.count = count
        # set by stop(); also used as an interruptible sleep between cycles
        self._stop_event = threading.Event()
        self._thread = None

    # True while the monitoring thread is alive
    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # starts the monitoring thread
    def start(self):
        if self.is_running:
            return
        self._stop_event.clear()
        # daemon thread so an open monitor never keeps the app from closing
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    # signals the monitoring thread to stop
    def stop(self):
        self._stop_event.set()
        thread = self._thread
        # never join from inside the monitor thread itself (e.g. stop() called in on_update)
        if thread and thread is not threading.current_thread():
            thread.join(timeout=2)

    # one monitoring cycle: ping everything, summarize, report
    def _poll_once(self):
        ping_devices(self.devices, count=self.count)
        summary = summarize(self.devices)
        return {
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "devices": self.devices,
            "summary": summary,
            "health_score": summary["health_score"],
        }

    # thread body: repeat cycles until stop() is called
    def _run(self):
        while not self._stop_event.is_set():
            try:
                snapshot = self._poll_once()
            except Exception:
                snapshot = None
            if snapshot is not None and self.on_update and not self._stop_event.is_set():
                # a broken callback must not kill the monitoring loop
                try:
                    self.on_update(snapshot)
                except Exception:
                    pass
            # wait() returns early as soon as stop() sets the event
            self._stop_event.wait(self.interval)
