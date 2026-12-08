import tempfile
import unittest
from pathlib import Path

from chat_history import ChatHistoryError, ChatHistoryStore


class ChatHistoryStoreTests(unittest.TestCase):
    def test_round_trip_user_messages_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            store = ChatHistoryStore(Path(temporary_directory) / "chat_history.jsonl")
            session_id = store.start_session("Mở trình duyệt")
            store.append_log(session_id, "[AI] Đang phân tích yêu cầu.")
            store.append_user(session_id, "Vui lòng chỉ mở trang chủ.")

            sessions = store.list_sessions()
            self.assertEqual(len(sessions), 1)
            session = store.get_session(session_id)
            self.assertEqual(session.title, "Mở trình duyệt")
            self.assertEqual(
                [(record.kind, record.content) for record in session.records],
                [
                    ("user", "Mở trình duyệt"),
                    ("log", "[AI] Đang phân tích yêu cầu."),
                    ("user", "Vui lòng chỉ mở trang chủ."),
                ],
            )

    def test_empty_store_and_corrupt_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "chat_history.jsonl"
            store = ChatHistoryStore(path)
            self.assertEqual(store.list_sessions(), [])

            path.write_text("{invalid json}\n", encoding="utf-8")
            with self.assertRaises(ChatHistoryError):
                store.list_sessions()


if __name__ == "__main__":
    unittest.main()
