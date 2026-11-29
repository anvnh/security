# Hướng dẫn chạy và trình bày demo CSRF

Tài liệu này dành cho người trình bày phòng lab. Chỉ chạy với dữ liệu synthetic
trên localhost; không dùng payload hoặc trang attacker để kiểm thử hệ thống bên
ngoài.

## 1. Chuẩn bị môi trường

Yêu cầu Python 3.13+.

### Windows PowerShell

```powershell
cd "D:\A - VKU - Security\security"
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python init_db.py reset
python run.py
```

### Windows Command Prompt

```cmd
cd /d "D:\A - VKU - Security\security"
python -m venv .venv
.venv\Scripts\activate.bat
pip install -r requirements.txt
python init_db.py reset
python run.py
```

### Linux/macOS

```bash
cd security
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python init_db.py reset
python run.py
```

Hai server sẽ chạy trên localhost:

- Blog mục tiêu: <http://127.0.0.1:5000/>
- Guide/trang điều khiển lab: <http://127.0.0.1:5001/lab/guide>
- Trang attacker CSRF: <http://127.0.0.1:5001/lab/csrf-attacker>

Dừng ứng dụng bằng `Ctrl+C`. Nếu cần reset trong khi ứng dụng không chạy:

```text
python init_db.py reset
```

## 2. Tài khoản trình diễn

| Username | Password |
|---|---|
| `alice` | `alice123` |
| `bob` | `bob123` |
| `admin` | `admin123` |

## 3. Luồng trình bày ngắn gọn

### Bước A — Giải thích bối cảnh

1. Mở Blog ở cổng `5000` và đăng nhập bằng `alice / alice123`.
2. Mở `/profile`, chỉ ra form **Profile settings** cập nhật bio.
3. Mở Guide ở cổng `5001`, giới thiệu hai origin khác nhau:
   - target: `127.0.0.1:5000`
   - attacker simulation: `127.0.0.1:5001`
4. Nói rõ browser có thể tự gửi cookie phiên target khi form từ trang attacker
   được submit; người dùng không cần bấm form trên target.

### Bước B — Chạy Vulnerable Mode

1. Trên Guide, nhấn **Secure Mode (ON)** để chuyển sang **Vulnerable Mode**.
2. Quay lại tab profile của Alice; không cần đăng nhập lại.
3. Mở trang attacker: <http://127.0.0.1:5001/lab/csrf-attacker>.
4. Nhấn **Submit Forged Profile Update**.
5. Quay lại `/profile` của Alice và refresh.

Kết quả mong đợi: bio trở thành:

```text
Profile changed by a forged cross-site request
```

Alice không tự submit form profile. Request forged vẫn được chấp nhận vì mode
này cố ý chỉ dựa vào session cookie.

### Bước C — Chạy Secure Mode

1. Trên Guide, chuyển lại **Secure Mode (ON)**.
2. Trên trang profile, sửa bio về một giá trị bình thường và nhấn **Save
   profile**. Đây là request hợp lệ vì form có hidden `csrf_token`.
3. Mở lại trang attacker và nhấn **Submit Forged Profile Update**.
4. Kiểm tra iframe kết quả: server trả `403 CSRF validation failed`.
5. Refresh profile: bio không bị đổi thành chuỗi forged.

Kết luận cần nói: cookie phiên vẫn tồn tại, nhưng request attacker thiếu token
được phát hành trong session nên server phân biệt được request giả mạo.

## 4. Kiểm tra trực tiếp bằng DevTools

Trong trình duyệt, mở Network và quan sát:

- Request hợp lệ từ `/profile`: `POST /profile/update` có form field
  `csrf_token=<random-value>`.
- Request từ attacker: cùng endpoint và có cookie session, nhưng không có
  `csrf_token`.
- Secure Mode: status `403`.
- Vulnerable Mode: redirect `302` về `/profile`, sau đó profile hiển thị bio đã
  bị đổi.

Không cần đọc cookie bằng JavaScript; cookie HttpOnly vẫn được browser gửi tự
động. Đây là ý quan trọng để phân biệt CSRF với đánh cắp cookie.

## 5. Kịch bản nói trong 3 phút

> “CSRF không cần kẻ tấn công biết mật khẩu hay đọc cookie. Nạn nhân đã có
> session hợp lệ, còn browser tự gắn session cookie vào request tới blog. Ở
> Vulnerable Mode, endpoint cập nhật bio không yêu cầu bằng chứng rằng request
> xuất phát từ form của blog, nên trang attacker có thể ép thay đổi dữ liệu. Ở
> Secure Mode, form thật chứa một token ngẫu nhiên gắn với session. Trang attacker
> không đọc được token cross-origin, vì vậy cùng request đó nhận 403. Token CSRF
> không thay thế authentication, authorization hay XSS defense; nó là một lớp
> chứng minh ý định của form.”

## 6. Reset và xử lý sự cố

### Reset database

Trên Guide nhấn **Reset Lab State**, hoặc chạy:

```text
python init_db.py reset
```

Reset khôi phục user, post, comment và mode mặc định Secure. Nếu session trình
duyệt còn cũ, logout/login lại để tạo session token mới.

### Một số lỗi thường gặp

- **Trang attacker trả 403 dù đang demo Vulnerable Mode:** kiểm tra Guide đã
  hiển thị `Secure Mode (OFF)` chưa; mode được lưu SQLite dùng chung cho hai
  server.
- **Profile không đổi trong Vulnerable Mode:** kiểm tra đã đăng nhập blog trong
  đúng browser/profile chưa. Cookie phụ thuộc host `127.0.0.1`; không trộn
  `localhost` với `127.0.0.1` trong cùng kịch bản.
- **PowerShell không cho activate venv:** có thể chạy trực tiếp
  `.venv\Scripts\python.exe -m pip install -r requirements.txt` và
  `.venv\Scripts\python.exe run.py`, hoặc điều chỉnh execution policy theo
  chính sách máy cá nhân.
- **Port đã được sử dụng:** dừng process cũ hoặc đặt `BLOG_PORT` và `LAB_PORT`
  sang port trống trước khi chạy.

## 7. Chạy test

```text
pytest
```

Riêng test CSRF:

```text
pytest tests/test_csrf.py -q
```

Test xác nhận: Secure Mode chặn token thiếu/sai, token đúng cho phép cập nhật,
Vulnerable Mode nhận request giả mạo, và trang attacker chỉ tồn tại trên lab
server chứ không bị lộ trên blog server.

## 8. Liên hệ với các demo khác

CSRF là section 4 trong `/lab/guide`, bên cạnh SQL Injection và XSS. Nên reset
lab trước mỗi nhóm trình bày để dữ liệu dễ dự đoán. Khi đang giải thích CSRF,
không cần chạy payload SQLi/XSS; chỉ tập trung vào cookie phiên, mutation,
cross-origin form, token và mã phản hồi `403`.
