# Product API

FastAPI và PostgreSQL cho phần ứng dụng TV2.

## Chạy local bằng Docker Compose

Tại thư mục checkout, mở PowerShell và chạy khi Docker Desktop đang hoạt động.
Lệnh đầu tạo mật khẩu ngẫu nhiên trong `.env` được Git bỏ qua, khi file chưa tồn tại.

```powershell
if (!(Test-Path .env)) { "DB_PASSWORD=$([guid]::NewGuid().ToString('N'))" | Set-Content .env }
$env:APP_VERSION = git rev-parse HEAD
docker compose up --build
```

Mở `http://localhost:8000/docs`, dùng **Try it out** để POST `/products` với
`{"name":"Coffee","price":"12.30"}`, rồi GET danh sách, GET theo ID vừa tạo,
PUT cùng ID với tên/giá mới và DELETE. POST trả 201, các GET/PUT trả 200,
DELETE trả 204. GET lại ID đã xóa trả 404.

Kiểm tra `/health/live`, `/health/ready` và `/version` tại cùng địa chỉ.
`/version` trả JSON có trường `sha` bằng `APP_VERSION`.
Compose dùng Dockerfile trong checkout, truyền đủ năm biến `DB_*` cho app,
với host `postgres`, port DB `5432` và cổng HTTP `8000`.
Trong terminal khác, chạy `docker compose down` để dừng. Dữ liệu PostgreSQL
được giữ trong volume `product_db`, giữ cùng mật khẩu trong `.env` cho các lần chạy sau.

## Chạy ứng dụng

Python 3.12 và PostgreSQL 16. Cài `pip install -r requirements.txt` rồi cung cấp
`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME` qua môi trường.
`DB_HOST` mặc định là `localhost`, `DB_PORT` mặc định là `5432`.
Ba biến thông tin đăng nhập và tên DB là bắt buộc.

```sh
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

App tạo bảng `products` trong DB đã tồn tại. Tài khoản DB cần quyền tạo bảng,
đọc, ghi và sử dụng sequence. Khóa advisory theo transaction tuần tự hóa việc
tạo bảng giữa các replica. App thử lại mỗi 2 giây khi khởi tạo DB thất bại.
Trong thời gian này `/health/live` và `/version` vẫn hoạt động,
`/health/ready` và CRUD trả 503. Kết nối dùng timeout 2 giây, câu lệnh và
chờ khóa dùng timeout 5 giây. Khi DB trở lại, readiness kiểm tra lại bằng kết nối mới.

## API

| Method | Path | Kết quả |
| --- | --- | --- |
| POST | `/products` | Tạo sản phẩm, 201 |
| GET | `/products` | Danh sách theo ID tăng dần |
| GET | `/products/{id}` | Chi tiết, 404 nếu thiếu |
| PUT | `/products/{id}` | Thay toàn bộ name và price, 404 nếu thiếu |
| DELETE | `/products/{id}` | Xóa, 204, 404 nếu thiếu |
| GET | `/health/live` | 200, độc lập với DB |
| GET | `/health/ready` | 200 khi đã tạo bảng và kết nối DB thành công, 503 khi lỗi DB |
| GET | `/version` | `{"sha": "<APP_VERSION>"}`, mặc định `unknown` |

Body tạo/cập nhật có dạng `{"name": "Coffee", "price": "12.30"}`.
Tên được bỏ khoảng trắng hai đầu, dài 1–255 ký tự. Giá không âm, tối đa
9,999,999,999.99 và hai chữ số thập phân. Giá trả về dưới dạng chuỗi decimal
để bảo toàn độ chính xác. Dữ liệu sai, trường thừa và ID ngoài phạm vi trả 422.
Xem OpenAPI tại `/docs`.

## Container và tích hợp GitOps

```sh
docker build --build-arg APP_VERSION="$(git rev-parse HEAD)" -t product-web:local .
```

Container chạy UID/GID `10001`, nghe `0.0.0.0:8000`. Các tên biến DB và probe
khớp `product-gitops/base/web-deployment.yaml` tại `ff4b0ca`.
TV3 cần truyền commit SHA qua build arg hoặc biến runtime `APP_VERSION`.
Tên biến này là lựa chọn tạm của TV2, cần đối chiếu với cấu hình TV3 khi được cung cấp.
Giữ thông tin đăng nhập ở biến môi trường hoặc Kubernetes Secret.

## Kiểm tra tại máy

Yêu cầu Docker đang chạy Linux containers và Python 3.12 trở lên trên máy.

```powershell
./scripts/check.ps1
```

Script chạy Ruff và `python tests/test_integration.py`. Bài integration tự build
image, tạo network riêng, hai app container và PostgreSQL `16-alpine` với mật khẩu
sinh ngẫu nhiên. Nó kiểm tra DB khởi động muộn, hai replica tạo bảng trên DB trống,
CRUD, 422/404, ghi đồng thời, ba endpoint vận hành, DB mất kết nối và phục hồi,
khởi động lại app và giữ dữ liệu. Tài nguyên test được dọn sau khi chạy.
Có thể chạy riêng integration bằng `python tests/test_integration.py`.

## Đầu vào còn thiếu

Repo GitHub đang trống tại thời điểm triển khai, chưa có `main`, nhánh TV2 hay
workflow CI để làm nền. Chưa tìm thấy bộ mã `nhom/product-web` trong các vị trí
đã tìm trên máy. App, test, Dockerfile và script ở checkout này được tạo mới.
Cần vị trí bộ mã đó để đối chiếu/tái sử dụng và cấu hình phiên bản của TV3 để
xác nhận `APP_VERSION`. Commit được giữ local cho đến khi có nhánh đích trên GitHub.
