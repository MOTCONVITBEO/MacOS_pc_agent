# macOS AppleScript & CLI Automation
Description: Mau lenh osascript, System Events va Touch ID Admin tren macOS khong chiem chuot.

## 1. Nguyen tac uu tien
- Uu tien `run_shell_command` voi `open -a`, `osascript -e`, `pbcopy`, `shortcuts run` cho tac vu he dieu hanh va ung dung macOS.
- Khi can click nut theo ten ma khong chiem chuot, doc `read_accessibility_tree(app_name)` truoc de lay ten button/menu chinh xac.

## 2. Mau lenh chuan
- **Mo ung dung / file:**
  `open -a "Notes"` hoac `open -a "Safari" "https://example.com"`
- **Click nut theo ten qua System Events (khong chiem chuot):**
  ```applescript
  osascript -e 'tell application "System Events" to tell process "Finder" to click button "New Folder" of window 1'
  ```
- **Dieu khien Safari / Chrome lay URL & tieu de tab hien tai:**
  ```applescript
  osascript -e 'tell application "Google Chrome" to get {URL, title} of active tab of front window'
  osascript -e 'tell application "Safari" to get {URL, name} of current tab of front window'
  ```
- **Tao ghi chu nhanh trong Notes:**
  ```applescript
  osascript -e 'tell application "Notes" to make new note at folder "Notes" with properties {body:"Noi dung ghi chu"}'
  ```
- **Chay lenh can quyen Admin / Touch ID (macOS):**
  ```applescript
  osascript -e 'do shell script "dscacheutil -flushcache" with administrator privileges'
  ```
  (macOS se tu bat hop thoai xac thuc Touch ID / mat khau he thong an toan.)
