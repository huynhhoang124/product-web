# Chạy tải đọc tại máy

`k6.js` gửi GET `/products` và GET `/version` theo tỷ lệ 1:1, rồi nghỉ 1 giây
trong mỗi vòng lặp của từng VU. Hai check yêu cầu HTTP 200. Threshold yêu cầu
`http_req_failed` bằng 0 và toàn bộ check đạt. Dữ liệu sản phẩm được giữ để chạy lặp.

Script nhận `BASE_URL` (mặc định `http://localhost:8000`), `VUS` (mặc định `10`)
và `DURATION` (mặc định `30s`). K6 chờ tối đa 5 giây để kết thúc vòng lặp cuối.
`http_req_duration` p95 bao gồm cả hai endpoint, đơn vị mili giây.

## Chạy bằng Docker trên PowerShell

Tại root repo, dùng `.env` local theo hướng dẫn README chính rồi chạy các lệnh sau.

```powershell
$env:APP_VERSION = git rev-parse HEAD
docker compose up --build -d
Invoke-RestMethod http://localhost:8000/health/ready
Invoke-RestMethod http://localhost:8000/version
New-Item -ItemType Directory -Path loadtest/results -Force | Out-Null
docker run --rm --network product-web_default --mount "type=bind,source=$PWD,target=/work" -w /work -e BASE_URL=http://web:8000 -e VUS=1 -e DURATION=5s grafana/k6:1.0.0 run --summary-export loadtest/results/smoke.json loadtest/k6.js
if ($LASTEXITCODE -ne 0) { throw 'Smoke load failed' }
foreach ($run in 1..3) {
    docker run --rm --network product-web_default --mount "type=bind,source=$PWD,target=/work" -w /work -e BASE_URL=http://web:8000 -e VUS=10 -e DURATION=30s grafana/k6:1.0.0 run --summary-export "loadtest/results/run$run.json" loadtest/k6.js
    if ($LASTEXITCODE -ne 0) { throw "Load run $run failed" }
}
```

Các lệnh trên dùng tên project mặc định `product-web`. Nếu đổi tên project Compose,
thay `product-web_default` bằng network tương ứng. K6 chạy trong network local và
gọi service `web` trên cổng 8000. `http://localhost:8000` dùng để kiểm tra từ host.
Image runner được pin tại `grafana/k6:1.0.0`.

Khi đã cài k6 trực tiếp trên máy, có thể chạy từ root repo bằng lệnh sau.

```sh
k6 run -e BASE_URL=http://localhost:8000 -e VUS=10 -e DURATION=30s --summary-export loadtest/results/native.json loadtest/k6.js
```

JSON summary lưu số request, request/giây, phân vị độ trễ, tỷ lệ lỗi và check.
Các trường tương ứng là `metrics.http_reqs.count`, `metrics.http_reqs.rate`,
`metrics.http_req_duration["p(95)"]`, `metrics.http_req_failed.value`.
Request/giây dùng thời lượng thực tế k6 đo, có thể gồm thời gian hoàn tất vòng cuối.
File JSON ở `results/` chứa output gốc cho lần đo được ghi trong báo cáo.

Script được tạo trong bước này vì chưa tìm thấy `loadtest/k6.js` trong checkout
hoặc bộ mã mẫu đã tìm trên máy.
