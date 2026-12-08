PC DESKTOP HYBRID AI AGENT
=========================
 Terminal: 
 /Users/minh.vu/.gemini/antigravity/scratch/macos-pc-agent/run.command
 Playwright MCP ext:
 https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm

1. TỔNG QUAN
------------
PC Desktop Hybrid AI Agent là ứng dụng AI điều khiển máy tính qua giao diện
CustomTkinter. Ứng dụng dùng nhiều nhà cung cấp AI để lập kế hoạch và chọn
công cụ theo thứ tự ưu tiên: MCP, CLI/AppleScript, cây Accessibility trên macOS,
rồi mới đến thao tác giao diện bằng chuột/bàn phím.

Trước các thao tác nhiều bước, Agent trình bày kế hoạch bằng tiếng Việt. Các
bước thực hiện, kết quả gọi công cụ và thông báo lỗi được hiển thị trong cửa
sổ log.

2. TÍNH NĂNG GIAO DIỆN
----------------------
- Cửa sổ desktop gọn, có thể bật/tắt Always on top.
- Chọn model AI từ models_config.json hoặc chọn một trong hai Browser Brain mode.
- Nút "Cấu hình AI" thêm/cập nhật Gemini, Claude, OpenAI, DeepSeek, OpenRouter
  hoặc Ollama Local; thay đổi được áp dụng ngay mà không cần khởi động lại.
- Nhập mục tiêu, chạy Agent bằng nút Start Agent hoặc Cmd+Enter.
- Có thể đính kèm tài liệu tham khảo (PDF có lớp văn bản, TXT, Markdown,
  code/config, CSV, HTML/XML, YAML/TOML) hoặc ảnh (PNG/JPG/WEBP/BMP/GIF).
  PDF scan không có lớp văn bản cần OCR trước. Trên macOS, nút "Chọn cửa sổ
  tham chiếu" cho phép click chọn một cửa sổ để chụp; hệ điều hành có thể yêu
  cầu quyền Screen Recording. Các tham chiếu được giữ trong bộ nhớ ứng dụng
  đến khi xóa hoặc thoát, và được gửi cho model đang chọn để lập kế hoạch cũng
  như thực thi. Chỉ đính kèm dữ liệu bạn đồng ý chia sẻ với model/provider đó.
- Tác vụ giao diện mặc định chạy qua Plan-and-Approve: AI lập kế hoạch
  không có tool (và không tự chụp màn hình ở bước này), sau đó chờ
  "Duyệt & Chạy"; có thể nhập góp ý và Cmd+Enter để yêu cầu sửa kế hoạch.
  "Hủy / Sửa lại" xóa kế hoạch tạm và không chạy tool. Khi ứng dụng đang
  thu nhỏ vào Menu Bar hoặc đang chọn một Chế độ nền (khác "Tắt"), bước
  lập kế hoạch và chờ duyệt được bỏ qua để chạy ngay.
- Các cụm "bỏ plan", "bo plan" hoặc "skip plan" (không phân biệt hoa thường)
  được bỏ khỏi lệnh và chạy ngay không chờ duyệt. Ctrl+Shift+Q là shortcut Quiz
  duy nhất, chạy Silent Quiz: thu nhỏ ứng dụng
  vào Menu Bar, xác minh chủ nhân cục bộ, rồi chụp toàn màn hình chính một lần.
  Ảnh đó được gửi trực tiếp cùng yêu cầu xử lý; AI cần nhận diện và xử lý tất cả
  câu hỏi nhìn thấy được, không chỉ câu đầu tiên. Nút chỉ bật khi có API key và
  model Gemini hỗ trợ Vision, danh tính không bị từ chối, và ứng dụng không bận.
  Chỉ cho phép click/nhập đáp án;
  không mở chat, popup hay dùng CLI/MCP. Tiến độ, kết quả và lý do không thể chạy
  được hiển thị trong log của ứng dụng.
- Cmd+T (hoặc Ctrl+T trên Windows) bắt đầu/dừng thu âm offline; sau 2 giây im
  lặng, faster-whisper chuyển lời nói thành văn bản và gửi lệnh. Khi đang ở
  Menu Bar, Chế độ nền hoặc Silent Quiz, lệnh nói qua Cmd+T giữ nguyên trạng thái
  ẩn (không tự bật cửa sổ), bỏ qua bước lập kế hoạch/duyệt và tự động bật Loa
  đọc để AI trả lời bằng giọng nói. Khi đang nghe ở chế độ nền, Menu Bar hiển
  thị "Lắng nghe". STT chạy cục bộ sau khi model Whisper được tải/cache; không
  dùng API nhận dạng giọng nói của macOS. Nếu microphone/quyền thu âm không khả
  dụng, ứng dụng khôi phục cửa sổ và focus ô nhập văn bản.
- Cmd+L (hoặc Ctrl+L trên Windows) bật/tắt đọc phản hồi bằng giọng nói (Piper
  offline hoặc macOS Say với giọng tiếng Việt Linh trên macOS). Có thể chọn
  engine TTS (Piper/macOS Say), model Whisper STT (tiny/base/small) và ngôn ngữ
  STT (mặc định Tiếng Việt để tránh nhận nhầm sang ngôn ngữ khác) ngay trên giao
  diện. Phản hồi luôn xuất đầy đủ trong log; nếu TTS hoặc thiết bị âm thanh lỗi,
  chế độ đọc tự tắt và ứng dụng tiếp tục bằng văn bản. Cmd+Shift+L (khi cửa sổ
  app đang mở) đọc kế hoạch chờ duyệt khi Loa đang bật.
- Trên macOS, phím tắt toàn cục dùng Quartz/CoreGraphics với mã phím thô;
  Windows/Linux dùng pynput. Nếu OS từ chối quyền Input Monitoring/
  Accessibility, ứng dụng dùng phím tắt nội bộ cửa sổ. Các nút Silent Quiz,
  Nói/Nhập và Đọc kế hoạch luôn hiện trên giao diện; checkbox "Loa đọc" bật/tắt
  Cmd+L tương ứng. Di chuột lên nút/điều khiển để xem chức năng và shortcut
  tương ứng.
- Các phím tắt điều khiển (trên Windows thay Cmd bằng Ctrl, Option bằng Alt):
  Start Cmd+Enter; Stop Esc hoặc Cmd+.; Silent Quiz Ctrl+Shift+Q; Loa Cmd+L;
  Micro Cmd+T; đọc kế hoạch Cmd+Shift+L; cấu hình AI Cmd+Shift+A; Reload MCP
  Cmd+Shift+I; chế độ nền Cmd+Option+1 đến Cmd+Option+4; thêm tài liệu/ảnh
  Cmd+O; chụp/chọn cửa sổ tham chiếu Cmd+Shift+O; xóa tham chiếu
  Cmd+Option+Backspace; tự chẩn đoán/vá lỗi Cmd+Shift+H; Morning Briefing
  Cmd+Shift+M; Fallback Cmd+Shift+V; đăng ký khuôn mặt Cmd+Shift+F; duyệt kế hoạch
  Cmd+Shift+Enter; hủy kế hoạch Cmd+Shift+Esc; bật/tắt Always on top
  Cmd+Option+T; ẩn vào Menu Bar Ctrl+Shift+M; bật/tắt xác nhận CLI Cmd+Option+C;
  bật/tắt tự chào khi mở app Cmd+Option+B; Readme Cmd+Shift+R; mở thư mục
  dự án Cmd+Shift+D; xóa log Cmd+Shift+K; mở History Cmd+Shift+Y. Các gợi ý
  Morning Briefing dùng Cmd+1, Cmd+2 hoặc Cmd+3 theo thứ tự hiển thị.
- Nút "Menu Bar" ẩn cửa sổ chính và hiện biểu tượng Ⓜ️, chấm màu cùng chữ
  trạng thái trên Menu Bar macOS; bấm biểu tượng rồi chọn "Mở cửa sổ" để
  khôi phục hoặc "Thoát" để đóng ứng dụng. Trên Windows/Linux, nút này giữ
  widget trạng thái nổi để khôi phục cửa sổ. Ứng dụng tiếp tục chạy và tác vụ
  không bị dừng.
- Dừng Agent bằng nút Stop, phím Esc hoặc Cmd+. trên macOS.
- Hiển thị log thao tác trực tiếp; có nút Clear Log và nút Readme.
- Nút History lưu và liệt kê các phiên chat cục bộ. Mỗi phiên giữ lệnh người
  dùng, góp ý kế hoạch và các dòng log/AI hiển thị trong ứng dụng tại
  chat_history.jsonl. Chọn phiên để xem trước rồi bấm "Tải phiên vào cửa sổ
  chính"; lịch sử được đưa vào Log và lệnh đầu tiên vào ô nhập, không tự chạy.
  Clear Log chỉ xóa màn hình hiện tại, không xóa dữ liệu History. Nội dung lịch
  sử có thể chứa dữ liệu nhạy cảm; file chỉ được ghi trên máy này và được
  loại khỏi Git bằng .gitignore.
- Nút "Mở folder" mở thư mục mã nguồn dự án bằng trình quản lý tệp mặc định.
- "Chế độ nền" là cách Agent thao tác trong tác vụ, không phải chế độ thu nhỏ
  ứng dụng. Có thể chọn một trong ba phương án; mặc định là "Tắt". Chế độ
  Playwright và AppleScript chặn tool chuột/bàn phím thật; Xvfb chỉ hoạt động
  trên Linux khi ứng dụng được chạy bên trong display ảo.
- Tùy chọn hỏi xác nhận trước mỗi lệnh CLI.
- Ứng dụng ghi nhớ trạng thái các checkbox Always on top, xác nhận lệnh CLI,
  Loa đọc cùng lựa chọn engine TTS và model Whisper STT giữa các lần chạy
  trong profile/ui_preferences.json. Tùy chọn tự chào khi mở ứng dụng được lưu
  riêng trong hồ sơ trợ lý.
- Trên macOS, tool chỉ đọc `read_accessibility_tree` liệt kê role, nhãn, mô tả,
  vị trí/kích thước và trạng thái bật của các phần tử trong cửa sổ app. Tool
  không click, không gõ và không đọc giá trị trường nhập; cần cấp quyền
  Accessibility. Có thể chỉ định tên tiến trình hoặc để trống để đọc app trước.
- Nút "Tự chẩn đoán & Vá lỗi" đưa lỗi gần nhất vào ngữ cảnh và hướng Agent đọc
  các file mã nguồn liên quan trước khi đề xuất kế hoạch sửa.
- Morning Briefing có thể chạy bằng nút "Khởi động phiên trợ lý" hoặc tự động
  khi mở ứng dụng nếu bật tùy chọn. Briefing hiển thị lời chào và tối đa ba
  gợi ý dạng nút bấm; có thể bật đọc giọng nói Piper.
- Nút "Đăng ký khuôn mặt" lưu mẫu ảnh cục bộ trong profile/; quyền camera có
  thể bị từ chối hoặc không có camera, trường hợp đó sẽ dùng tài khoản hệ điều
  hành làm phương án dự phòng.

3. ĐIỀU KHIỂN MÀN HÌNH VÀ MÁY TÍNH
----------------------------------
- Chụp màn hình và gửi ảnh cho model hỗ trợ Vision để nhận biết ngữ cảnh desktop.
- Tài liệu văn bản tham khảo được đưa vào ngữ cảnh của cả bước lập kế hoạch lẫn
  vòng lặp thực thi; ảnh tham khảo được gửi cùng ảnh màn hình hiện tại cho model
  hỗ trợ Vision. Gemini Web nhận một ảnh ghép có nhãn; Google AI Mode và model
  text-only không nhận ảnh, ứng dụng ghi rõ khi bỏ qua ảnh.
- Giảm kích thước ảnh và giới hạn số ảnh cũ trong lịch sử để tiết kiệm token.
- Click chuột trái/phải/giữa, click kép; tọa độ do Agent cung cấp được chuẩn hóa
  trong khoảng 0-1000 và giới hạn trong kích thước màn hình.
- Trên macOS, `read_accessibility_tree` đọc cây UI của app đang ở trước hoặc app
  được chỉ định, giới hạn tối đa 120 phần tử và không lấy giá trị trong trường
  nhập. Agent ưu tiên dùng cây này để xác định control trước khi cân nhắc ảnh
  chụp màn hình; hành động có thể dùng AppleScript/System Events.
- Nhập văn bản Unicode/tiếng Việt bằng clipboard paste.
- Bấm phím đơn hoặc tổ hợp phím; hỗ trợ alias Cmd/Ctrl, Alt/Option, Enter, Esc.
- FailSafe của PyAutoGUI dừng thao tác nếu chuột được đưa đến góc trên-trái.

4. CLI VÀ MCP
-------------
- Chạy lệnh bằng zsh/bash trên macOS/Linux hoặc PowerShell trên Windows.
- Lệnh CLI có timeout 20 giây; đầu ra dài được cắt ngắn để tiết kiệm token.
- Trên macOS, lệnh cần quyền quản trị có thể dùng AppleScript để hiển thị yêu
  cầu xác thực hệ thống.
- Safety Guard nhận diện một số mẫu lệnh nguy hiểm; lệnh có thể bị từ chối nếu
  không có luồng xác nhận an toàn.
- MCPBridge kết nối MCP server qua stdio, nạp tool và schema từ mcp_servers.json,
  sau đó đưa các tool đó vào model đang chọn. Có thể tải lại kết nối bằng Reload
  MCP khi Agent đang dừng.
- Cấu hình mặc định bật MCP filesystem server với thư mục ~/Desktop. Hãy xem
  lại mcp_servers.json trước khi thêm server hoặc thay đổi quyền truy cập.
- Nếu terminal hiện `write EPIPE` từ `@modelcontextprotocol/sdk/server/stdio.js`,
  tiến trình MCP đã ghi vào stdout sau khi đầu đọc của kết nối stdio đóng; đây
  không phải lỗi quyền đọc thư mục. Ứng dụng tuần tự hóa kết nối/reload/tool và
  đợi transport hoàn tất dọn dẹp trước khi dừng event loop. Không chạy MCP server
  stdio trực tiếp trong terminal. Nếu lỗi vẫn xuất hiện, tạm đặt
  `mcpServers.filesystem.enabled` thành `false` trong `mcp_servers.json` rồi mở
  lại ứng dụng: nếu lỗi còn, nó đến từ một MCP host/cấu hình khác; nếu hết, ghi
  lại thời điểm (khi khởi động, khi Reload MCP, hay khi thoát) để khoanh vùng
  transport cụ thể.
- Playwright MCP có sẵn cấu hình mẫu nhưng tắt mặc định. Để dùng chế độ nền
  Playwright, cài Playwright MCP browser extension vào Chrome, đổi
  `mcpServers.playwright.enabled` thành `true`, rồi nhấn Reload MCP. Extension
  kết nối tới phiên Chrome hiện tại; nếu không dùng extension, hãy thay args
  bằng `["-y", "@playwright/mcp@latest", "--headless"]` để dùng một profile
  trình duyệt riêng.
- Chế độ AppleScript dùng `osascript`/System Events, không dùng tọa độ chuột.
  `read_accessibility_tree` cung cấp nhãn và bounds chỉ đọc; macOS có thể yêu
  cầu cấp quyền Accessibility/Automation cho ứng dụng chạy Agent. Một số app
  không cung cấp đủ thông tin UI để điều khiển; khi đó báo giới hạn hoặc mới
  chuyển sang GUI hình ảnh nếu chế độ nền cho phép.
- Chế độ Xvfb chỉ dành cho Linux. Hãy khởi chạy ứng dụng trong môi trường Xvfb
  (ví dụ `xvfb-run -a ...`); PyAutoGUI sẽ thao tác trên display được gán cho
  tiến trình, không phải màn hình vật lý. Chế độ này không khả dụng trên macOS.

5. ĐA NHÀ CUNG CẤP AI VÀ VÒNG LẶP AGENT
---------------------------
- LiteLLM điều phối Claude (Anthropic), OpenAI/ChatGPT, DeepSeek, OpenRouter và
  Ollama Local; Gemini tiếp tục dùng Google GenAI SDK.
- Danh sách model, Base URL, tên biến API key và khả năng Vision được cấu hình
  trong models_config.json. Nếu file chưa có, ứng dụng tự tạo cấu hình mẫu.
- API key nhập từ cửa sổ "Cấu hình AI" được lưu vào .env (quyền file giới hạn
  trên macOS/Linux) và không ghi vào models_config.json.
- Gemini hỗ trợ GEMINI_API_KEY hoặc nhiều key trong GEMINI_API_KEYS. Xoay vòng
  key và thử lại khi gặp giới hạn tốc độ/lỗi server; quota Gemini kích hoạt
  Browser Brain fallback như mô tả dưới đây.
- Model text-only (mặc định DeepSeek V3 và Ollama Local) không chụp/gửi ảnh;
  các tool GUI/Vision được ẩn và chặn, còn tool CLI/MCP và kết quả văn bản vẫn
  hoạt động. Có thể bật/tắt Vision cho từng cấu hình trong models_config.json
  hoặc cửa sổ cấu hình AI.
- Mỗi đợt chạy tối đa 15 bước; đến giới hạn, popup cho chọn tiếp tục thêm
  15 bước, dừng hoặc chạy không giới hạn. Chế độ CLI hỏi lựa chọn tương tự.
- Không tự chụp màn hình ở đầu tác vụ thông thường (chỉ chụp cho Silent Quiz
  hoặc khi bạn đính kèm cửa sổ/yêu cầu xem màn hình qua observe_screen). Chỉ
  chụp thêm sau thao tác GUI hoặc khi Agent gọi observe_screen.
- Lịch sử ảnh được cắt gọn để giảm lượng token gửi lên model.
- Bộ chọn Model AI có các model trong models_config.json, Google AI Mode và
  Gemini Web.
- Hai Browser Brain mode dùng phiên đăng nhập Google trong Chrome/Chromium với
  profile lưu tại browser_brain_profile; không cần Gemini API key. Người dùng
  đăng nhập thủ công trong cửa sổ trình duyệt khi được nhắc.
- Gemini Web có thể nhận ảnh chụp màn hình; Google AI Mode chỉ nhận văn bản.
  Phản hồi JSON theo schema tool được chuyển thành lệnh GUI/CLI/MCP trong ứng
  dụng; tool vẫn đi qua các cơ chế xác nhận hiện có.
- Khi API trả lỗi quota (429/RESOURCE_EXHAUSTED/QUOTA_EXCEEDED), ứng dụng tự
  chuyển sang Gemini Web và tiếp tục mục tiêu; nếu trình duyệt chưa đăng nhập,
  hãy đăng nhập thủ công trong cửa sổ vừa mở. Agent chuyển tối đa 20 kết quả
  tool gần nhất; với thao tác cũ hơn, Browser Brain được yêu cầu kiểm tra trạng
  thái hiện tại trước khi hành động để tránh lặp lại.
- Các chế độ web và tự động fallback vẫn tuân theo giới hạn, điều kiện sử dụng
  và khả năng truy cập của tài khoản Google.

6. TỰ SỬA CODE, BACKUP VÀ WATCHDOG
----------------------------------
- read_project_code đọc file .py/.json trong dự án và thêm số dòng.
- patch_project_code chỉ sửa file .py/.json đã tồn tại bên trong PROJECT_ROOT.
- Mã Python mới được kiểm tra bằng ast.parse; JSON mới được kiểm tra bằng
  json.loads. Lỗi cú pháp được trả về và file gốc không bị ghi đè.
- Trước khi ghi, file gốc được sao lưu vào .backups/; thay đổi được ghi an toàn
  và tool trả về unified diff.
- rollback_last_change khôi phục bản backup mới nhất của file.
- Trước khi ghi code, giao diện hiển thị kế hoạch và cho người dùng chọn
  "Duyệt & Vá code" hoặc "Từ chối". Nếu yêu cầu gốc có câu "bỏ plan", bước duyệt
  này được bỏ qua.
- Mỗi lần sửa hoặc rollback thành công tự ghi thời gian, file và lý do vào phần
  lịch sử cập nhật bên dưới; bản Readme trước đó cũng được sao lưu trong .backups/.
- Nút "Fallback" (Cmd+Shift+V) mở danh sách backup mã nguồn trong .backups/.
  Chọn một bản để khôi phục hoặc xóa. Trước khi khôi phục, phiên bản hiện tại
  cũng được sao lưu để có thể quay lại; ứng dụng sẽ khởi động lại sau khi restore.
  Backup đang được watchdog dùng để khôi phục sau crash sẽ tạm thời không thể xóa.
  Thư mục .backups/ được loại khỏi Git.
- Sau khi sửa hoặc rollback thành công, ứng dụng thoát với mã 42 để launcher.py
  khởi động lại main.py.
- Nếu ứng dụng crash trong 5 giây sau lần sửa vừa rồi, launcher.py thử rollback
  file mới nhất và khởi động lại ứng dụng.
- Khi sửa code từ CLI, lần khởi động tiếp theo chuyển sang giao diện desktop để
  không lặp lại cùng một yêu cầu CLI.

Lưu ý: Kiểm tra AST/JSON xác nhận cú pháp, không thay thế cho việc chạy test
hoặc đánh giá tính đúng đắn của thay đổi. Hãy đọc kế hoạch trước khi duyệt.

7. DANH TÍNH CỤC BỘ, THÓI QUEN VÀ MORNING BRIEFING
---------------------------------------------------
- Hồ sơ riêng được lưu trong profile/ (identity.json, habits.json và tùy chọn
  owner_face.jpg). Thư mục này được loại khỏi Git; trên POSIX quyền thư mục và
  tệp được giới hạn cho tài khoản hiện tại.
- Lần chạy đầu tiên, tài khoản OS hiện tại trở thành owner_username. Nếu tên
  tài khoản không khớp, ứng dụng chạy ở chế độ khách và không cấp MCP, CLI,
  điều khiển GUI hoặc tự sửa code. Khách vẫn có thể hỏi đáp thông thường.
- OpenCV có thể nhận diện một khuôn mặt và so sánh histogram màu cục bộ trong
  tối đa 2 giây khi đã đăng ký ảnh mẫu. Camera được giải phóng sau kiểm tra.
  Ảnh/mẫu không được gửi lên model hoặc dịch vụ mạng; chỉ yêu cầu thời tiết
  gửi truy vấn city tới wttr.in.
- Nếu đã có ảnh mẫu, ứng dụng yêu cầu xác minh mẫu hiện tại trước khi cho phép
  thay thế ảnh; lần đăng ký đầu tiên được phép sau khi khớp tài khoản OS.
- So khớp histogram là heuristic đơn giản, không có kiểm tra sống (liveness)
  và không phải xác thực sinh trắc học an toàn. Nếu camera/OpenCV không khả
  dụng hoặc không thấy khuôn mặt, ứng dụng dùng OS username theo graceful
  fallback. Không coi cơ chế này là rào chắn bảo mật đối với người có quyền
  truy cập cùng phiên tài khoản hệ điều hành.
- Chỉ sau khi xác minh owner, yêu cầu được ghi cục bộ vào profile/habits.json
  theo khung Sáng/Trưa/Chiều/Tối. Danh sách giữ tối đa 20 mục gần nhất và Briefing
  chỉ gửi tối đa 5 thói quen của owner cho model. Phiên khách không đọc hoặc gửi
  lịch sử thói quen.
- Tùy chọn "Tự động chào & gợi ý khi mở app" được lưu cục bộ và mặc định tắt.
  Briefing lấy thời tiết Hanoi từ wttr.in với timeout 3 giây, rồi tạo lời chào
  cùng 2–3 gợi ý nhanh. Lời chào chỉ được đọc khi bật "Loa Piper".
- Piper dùng voice tiếng Việt `vi_VN-vais1000-medium` và tự tải model vào
  `voice_models/` lần đầu phát nếu chưa có. Có thể đặt `PIPER_MODEL` trong
  `.env` để chọn model ONNX riêng. Tổng hợp và phát âm thanh chạy cục bộ.

8. CÀI ĐẶT VÀ CHẠY
------------------
1. Cài các gói phụ thuộc trong requirements.txt vào môi trường Python của dự án.
   Nếu không cài hoặc không có Chrome trên máy, cài Chromium cho Playwright:
       ./.venv/bin/python -m playwright install chromium
2. Tạo file .env từ .env.example và điền Gemini API key nếu dùng Gemini:
       GEMINI_API_KEY=your_api_key_here
   Có thể dùng GEMINI_API_KEYS để cấu hình nhiều key, cách nhau bằng dấu phẩy.
   Các key Claude/OpenAI/DeepSeek/OpenRouter có thể nhập trong nút "Cấu hình AI".
   Ollama Local không cần API key; hãy cài/chạy Ollama và tải model tương ứng.
   `opencv-python` và `requests` được dùng cho camera cục bộ và thời tiết.
   `pynput`, `faster-whisper`, `piper-tts`, `sounddevice`, `soundfile` và `numpy`
   cung cấp phím tắt toàn cục cùng giọng nói offline. Whisper tải model `base`
   lần đầu dùng; Piper tự tải model tiếng Việt vào `voice_models/` nếu chưa có.
   macOS có thể cần cấp quyền Microphone, Input Monitoring và Accessibility;
   nếu bị từ chối, UI chuyển sang nhập/xuất văn bản và các nút thay thế.
3. Khởi động giao diện trên macOS:
       ./run.command
   Lệnh này dùng .venv và chạy qua launcher.py.
4. Chạy một mục tiêu từ Terminal:
       ./.venv/bin/python launcher.py --cli "Mở ứng dụng Calculator"
   Thêm --confirm-cli để hỏi xác nhận trước mỗi lệnh shell. Thêm --model TEN_MODEL
   để ghi đè Gemini model. Dùng --brain-mode google-ai-mode hoặc --brain-mode
   gemini-web để chọn Browser Brain; hai chế độ này không yêu cầu API key.

9. CÁC FILE CHÍNH
-----------------
- main.py: giao diện, ReAct loop, đăng ký tool và chạy chế độ CLI.
- assistant_identity.py: kiểm tra owner cục bộ, ảnh camera, thói quen và thời tiết.
- llm_router.py: tải cấu hình provider, chuẩn hóa chat/tool schema và response.
- models_config.json: danh sách model/provider, API key env và cấu hình Vision.
- pc_tools.py: đọc Accessibility Tree trên macOS, thao tác màn hình, bàn phím,
  clipboard và lệnh shell.
- mcp_bridge.py: kết nối và điều phối MCP server.
- browser_brain.py: Playwright persistent browser cho Gemini Web và Google AI Mode.
- self_editor.py: đọc, kiểm tra, sao lưu, sửa và rollback mã nguồn.
- chat_history.py: lưu lệnh người dùng và log phiên chat cục bộ.
- launcher.py: watchdog khởi động lại và rollback khi crash sớm.
- mcp_servers.json: cấu hình MCP server.
- .env.example: mẫu cấu hình API key/model.
- requirements.txt: các gói Python cần thiết.

10. LỊCH SỬ CẬP NHẬT TỰ ĐỘNG
----------------------------------
Công cụ self-editor tự thêm các thay đổi mã nguồn tiếp theo vào cuối mục này.
- 2026-12-06T02:49:18Z | Cập nhật skill_manager.py | Khởi tạo module skill_manager.py để quản lý Kỹ năng động và tự động tạo 3 file kỹ năng chuẩn.
