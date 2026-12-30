# Thiết Kế Cơ Sở Dữ Liệu (`data/dashboard.db`)

Hệ thống sử dụng **SQLite** (file `data/dashboard.db`, khởi tạo tự động trong [server.py](file:///C:/Users/ADMIN/.gemini/antigravity/scratch/vn-market-dashboard/server.py)) với 5 bảng chính. Toàn bộ dữ liệu cá nhân (`sessions`, `portfolio`, `alerts`, `watchlist`) được gắn khóa ngoại `user_id` trỏ về `users(id)` kèm `ON DELETE CASCADE` để cô lập dữ liệu giữa các người dùng.

## Sơ đồ quan hệ giữa các bảng (ERD)

```mermaid
erDiagram
    users ||--o{ sessions : "co_nhieu_phien"
    users ||--o{ portfolio : "so_huu_danh_muc"
    users ||--o{ alerts : "cai_dat_canh_bao"
    users ||--o{ watchlist : "theo_doi_ma"

    users {
        INTEGER id PK
        TEXT username UK
        TEXT password_hash
        REAL created_at
    }

    sessions {
        TEXT token PK
        INTEGER user_id FK
        REAL expires_at
    }

    portfolio {
        TEXT id PK
        INTEGER user_id FK
        TEXT asset_type
        TEXT symbol
        TEXT name
        REAL quantity
        TEXT unit
        REAL avg_price
        TEXT note
    }

    alerts {
        TEXT id PK
        INTEGER user_id FK
        TEXT asset_type
        TEXT symbol
        TEXT label
        TEXT condition
        REAL target_price
        INTEGER enabled
    }

    watchlist {
        INTEGER user_id PK,FK
        TEXT symbol PK
    }
```

---

## Chi tiết từng bảng

### 1. `users` — Tài khoản người dùng
| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Mã định danh duy nhất của user |
| `username` | `TEXT` | `UNIQUE NOT NULL` | Tên đăng nhập (3–32 ký tự, chữ thường) |
| `password_hash` | `TEXT` | `NOT NULL` | Mật khẩu băm `PBKDF2-HMAC-SHA256` dạng `salt$hash` |
| `created_at` | `REAL` | `NOT NULL` | Thời điểm tạo tài khoản (Unix timestamp) |

### 2. `sessions` — Phiên đăng nhập
| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `token` | `TEXT` | `PRIMARY KEY` | Chuỗi token ngẫu nhiên lưu trong cookie `vn_session` (`HttpOnly`) |
| `user_id` | `INTEGER` | `NOT NULL`, `FK -> users(id)` | Chủ sở hữu phiên đăng nhập |
| `expires_at` | `REAL` | `NOT NULL` | Thời điểm hết hạn (mặc định 7 ngày) |

### 3. `portfolio` — Danh mục tài sản nắm giữ
| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `TEXT` | `PRIMARY KEY` | Mã khoản đầu tư (VD: `pf-...`) |
| `user_id` | `INTEGER` | `NOT NULL`, `FK -> users(id)` | User sở hữu khoản đầu tư |
| `asset_type` | `TEXT` | `NOT NULL` | Loại tài sản: `gold` hoặc `stock` |
| `symbol` | `TEXT` | `NOT NULL` | Mã vàng (`sjc_hcm`, `nhan_9999`...) hoặc mã cổ phiếu (`FPT`, `VCB`...) |
| `name` | `TEXT` | `NOT NULL` | Tên hiển thị |
| `quantity` | `REAL` | `NOT NULL` | Số lượng (`lượng` với vàng, `cp` với cổ phiếu) |
| `unit` | `TEXT` | `NOT NULL` | Đơn vị tính (`lượng` / `cp`) |
| `avg_price` | `REAL` | `NOT NULL` | Giá vốn trung bình (VNĐ) |
| `note` | `TEXT` | `NOT NULL DEFAULT ''` | Ghi chú cá nhân |

### 4. `alerts` — Cảnh báo giá mục tiêu
| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `TEXT` | `PRIMARY KEY` | Mã cảnh báo (VD: `al-...`) |
| `user_id` | `INTEGER` | `NOT NULL`, `FK -> users(id)` | User đặt cảnh báo |
| `asset_type` | `TEXT` | `NOT NULL` | Loại tài sản: `gold` hoặc `stock` |
| `symbol` | `TEXT` | `NOT NULL` | Mã vàng hoặc mã cổ phiếu |
| `label` | `TEXT` | `NOT NULL` | Nhãn hiển thị trên banner |
| `condition` | `TEXT` | `NOT NULL` | Điều kiện: `above` (`≥`) hoặc `below` (`≤`) |
| `target_price` | `REAL` | `NOT NULL` | Mức giá mục tiêu (VNĐ) |
| `enabled` | `INTEGER` | `NOT NULL DEFAULT 1` | Trạng thái bật (`1`) / tắt (`0`) |

### 5. `watchlist` — Danh sách cổ phiếu theo dõi
| Cột | Kiểu | Ràng buộc | Mô tả |
|---|---|---|---|
| `user_id` | `INTEGER` | `PRIMARY KEY (user_id, symbol)`, `FK -> users(id)` | User theo dõi |
| `symbol` | `TEXT` | `PRIMARY KEY (user_id, symbol)` | Mã cổ phiếu (VD: `VCB`, `FPT`, `HPG`...) |
