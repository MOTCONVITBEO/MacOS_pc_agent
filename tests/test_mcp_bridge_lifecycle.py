import threading
import time
import unittest
from unittest.mock import patch

from mcp_bridge import MCPBridge


class MCPBridgeLifecycleTests(unittest.TestCase):
    def test_concurrent_starts_are_serialized(self) -> None:
        bridge = MCPBridge()
        state_lock = threading.Lock()
        active_starts = 0
        max_active_starts = 0

        def fake_start(_reserved_names=None):
            nonlocal active_starts, max_active_starts
            with state_lock:
                active_starts += 1
                max_active_starts = max(max_active_starts, active_starts)
            time.sleep(0.03)
            with state_lock:
                active_starts -= 1
            return []

        with patch.object(bridge, "_start_locked", side_effect=fake_start):
            threads = [
                threading.Thread(target=bridge.start),
                threading.Thread(target=bridge.start),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=1)

        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(max_active_starts, 1)

    def test_close_waits_for_lifecycle_before_stopping_loop(self) -> None:
        log_messages: list[str] = []
        bridge = MCPBridge(log_callback=log_messages.append)
        loop_stopped = threading.Event()
        joined = threading.Event()

        class FakeLoop:
            def call_soon_threadsafe(self, callback):
                callback()

            def stop(self):
                loop_stopped.set()

        class FakeThread:
            def join(self):
                joined.set()

        class SlowFuture:
            def __init__(self) -> None:
                self.waits = 0

            def result(self, timeout=None):
                self.waits += 1
                if timeout is not None:
                    raise TimeoutError("still closing")
                if loop_stopped.is_set():
                    raise AssertionError("event loop stopped before lifecycle completion")

        bridge._loop = FakeLoop()
        bridge._thread = FakeThread()
        bridge._stop_async_event = threading.Event()
        bridge._lifecycle_future = SlowFuture()
        future = bridge._lifecycle_future

        bridge.close()

        self.assertEqual(future.waits, 2)
        self.assertTrue(loop_stopped.is_set())
        self.assertTrue(joined.is_set())
        self.assertTrue(any("waiting for server transports" in item for item in log_messages))


if __name__ == "__main__":
    unittest.main()
