# Kết quả tải local cho TV5

Đo ngày 12/12/2026. Smoke chạy trước, tiếp theo là ba lượt cùng cấu hình chạy nối tiếp.
Số liệu lấy từ các file summary JSON do k6 xuất, làm tròn hai chữ số thập phân.

| Lượt | VU | Thời lượng cấu hình | Request | Request/giây | p95 HTTP (ms) | Tỷ lệ lỗi | Check đạt |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| [Smoke](results/smoke.json) | 1 | 5s | 10 | 1.96 | 19.21 | 0% | 10/10 |
| [1](results/run1.json) | 10 | 30s | 588 | 19.01 | 57.67 | 0% | 588/588 |
| [2](results/run2.json) | 10 | 30s | 600 | 19.36 | 40.69 | 0% | 600/600 |
| [3](results/run3.json) | 10 | 30s | 588 | 18.97 | 51.28 | 0% | 588/588 |

Ba lượt đo có tổng 1.776 request, tất cả check HTTP 200 đạt và cả hai threshold
`http_req_failed rate==0`, `checks rate==1` đạt. Mỗi p95 ở bảng là phân vị của
lượt tương ứng, gộp hai endpoint đọc. Request/giây lấy trực tiếp từ
`metrics.http_reqs.rate`.

K6 cho vòng lặp cuối hoàn tất trong `gracefulStop=5s`. Khoảng thời gian tổng hợp
suy ra từ `http_reqs.count / http_reqs.rate` lần lượt là 5.091 giây cho smoke,
30.935 / 30.994 / 30.997 giây cho ba lượt đo.

## Điều kiện đo

- App lấy từ `main`, SHA `/version` trước và sau tải đều là
  `69626189335bed3bbedf6cbbdd1d848e2a343908`. App build bằng Dockerfile hiện có,
  Python 3.12 Alpine, một tiến trình Uvicorn nghe `0.0.0.0:8000`.
- PostgreSQL `16-alpine`, một container và volume local của Compose. Bảng sản phẩm
  có 0 bản ghi trước và sau tải. Readiness trả 200 trước và sau tải.
- Windows chạy Docker Desktop, Docker Engine 29.1.5 Linux/amd64. Docker VM cung cấp
  12 CPU và 8.148.692.992 byte RAM. App container dùng giới hạn mặc định của Docker.
  Một container RabbitMQ khác cũng đang chạy trên máy, tải nền của host chưa được cô lập.
- K6 v1.0.0 chạy trong container cùng network `product-web_default`, đích
  `BASE_URL=http://web:8000`. Image runner có digest
  `sha256:f21270290d702cbf0a7d6ba5d7ed100b63bcb233b558b885ed787547b3488279`.
- Executor `constant-vus`, 10 VU trong 30 giây cho mỗi lượt. Mỗi vòng gửi một GET
  `/products`, một GET `/version`, rồi `sleep(1)`. Timeout mỗi request là 10 giây,
  keep-alive mặc định k6. Mỗi lượt bắt đầu bằng một runner mới, app và DB chạy liên tục.
- Kết nối HTTP đi nội bộ Docker. Host cũng truy cập app qua `http://localhost:8000`.
  Các request chỉ đọc, không tạo dữ liệu mẫu. Số đo phản ánh tải đọc có pacing và
  dataset trống trong môi trường local này.

## Chạy lại

Các lệnh đầy đủ nằm trong [hướng dẫn](README.md). Đã thực hiện
`docker compose up --build -d`, kiểm tra readiness/version, smoke 1 VU/5s và ba
lượt 10 VU/30s bằng `grafana/k6:1.0.0 run --summary-export ... loadtest/k6.js`.
`ruff check .` và `git diff --check` đều đạt sau khi chạy tải.

Script và báo cáo hoạt động với bản app hiện tại, dùng riêng nhánh
`test/local-load` từ `origin/main`. Kết quả được ghi trước khi bật metric app từ PR #11.
