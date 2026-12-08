# Silent Quiz Solver (Full-Screen Multi-Question)
Description: Quy trinh phan tich anh man hinh cau hoi trac nghiem/dien tu, xac dinh toa do [0..1000] va chon dap an nhanh.

## 1. Quet toan bo anh dau vao
- Anh dau vao la toan bo man hinh. Quet tu tren xuong duoi, liet ke DAY DU tat ca cau hoi nhin thay (Cau 1, Cau 2, Cau 3, ...).
- Tuyet doi khong dung lai sau khi tra loi cau dau tien.

## 2. Xac dinh toa do chuan [0..1000]
- He toa do chuan hoa `(x, y)` nam trong khoang `0..1000` (`(0, 0)` goc tren-trai, `(1000, 1000)` goc duoi-phai).
- Voi cau hoi trac nghiem: click chinh giua radio button / checkbox / o dap an (`mouse_click(x, y)`).
- Voi o nhap / bang tinh (Google Sheets, form):
  1. `mouse_click(x, y, double=True)` hoac `mouse_click(x, y)` vao dung o can dien.
  2. Goi `type_text(text="...", press_enter=True)` de dan van ban co dau Tieng Viet chinh xac.

## 3. Xu ly loi & ket thuc
- Dung ngay anh dau vao cho luot hanh dong dau tien; chi goi `observe_screen` khi can kiem tra ket qua sau thao tac.
- Neu khong co cau hoi nao tren man hinh, khong goi tool va tra loi bat dau bang `NO_QUIZ`.
- Khi tat ca cau da duoc chon/dien, tom tat ngan gon dap an cua tung cau de doc ra loa.
