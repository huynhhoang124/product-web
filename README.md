# Product API

FastAPI và PostgreSQL cho phần ứng dụng TV2.

Chạy tải đọc bằng k6 theo [hướng dẫn local](loadtest/README.md).
Các số đo và điều kiện chạy được ghi trong [báo cáo tải local](loadtest/report.md).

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

### Metric Prometheus

`GET /metrics` trả Prometheus text format, độc lập với DB.

- `http_requests_total{method,path,status}` đếm request theo HTTP method, mẫu route
  và mã HTTP. Ví dụ `path="/products/{product_id}"` gom các ID vào cùng chuỗi metric.
  URL không khớp route dùng `path="__unmatched__"`. Request lỗi ngoài dự kiến được
  đếm với `status="500"`. Bộ đếm tăng khi middleware hoàn tất xử lý response.
- `product_web_build_info{sha="..."} 1` lấy `APP_VERSION` qua cùng hàm với `/version`,
  mặc định `unknown`. Mỗi scrape ghi nhận một giá trị SHA hiện tại.

Metric nằm trong bộ nhớ của từng tiến trình app và bắt đầu lại khi tiến trình khởi động.
Prometheus cần scrape từng replica để tổng hợp. Request scrape `/metrics` cũng được
đếm; giá trị của chính request scrape xuất hiện từ lần scrape kế tiếp.

Đã đối chiếu `product-gitops` tại `9398e8b`, query trong
`overlays/production/analysis.yaml` dùng `http_requests_total` với nhãn `status`
để chọn lỗi `5.*`. Query lọc thêm `namespace="product-prod"`, nên TV5 cần gắn
nhãn target `namespace` trong cấu hình scrape. Repo GitOps tại commit này chưa có
cấu hình scrape Prometheus hoặc dashboard Grafana để kiểm tra toàn tuyến.

Chạy Compose rồi gọi `/metrics`, gửi request tới `/products` và gọi `/metrics`
lần nữa để đối chiếu sample có `method="GET",path="/products",status="200"`.
So sánh nhãn `sha` của build info với JSON từ `/version`.

```sh
docker build --build-arg APP_VERSION="$(git rev-parse HEAD)" -t product-web:local .
```

Container chạy UID/GID `10001`, nghe `0.0.0.0:8000`. Các tên biến DB và probe
khớp `product-gitops/base/web-deployment.yaml` tại `ff4b0ca`.
CI truyền commit SHA qua build arg `APP_VERSION`.
Giữ thông tin đăng nhập ở biến môi trường hoặc Kubernetes Secret.

## Kiểm tra tại máy

Yêu cầu Docker đang chạy Linux containers và Python 3.12 trở lên trên máy.

```powershell
python -m venv .venv
. ./.venv/Scripts/Activate.ps1
python -m pip install -r requirements-dev.txt
./scripts/check.ps1
```

Script chạy `ruff check .` và
`pytest --cov=app --cov-report=term-missing --cov-fail-under=70`.
Pytest thu thập cả 4 bài unittest có sẵn và các bài test API mới.
Test API gọi app trong cùng tiến trình pytest để đo coverage, dùng PostgreSQL 16
trong container riêng với cổng host ngẫu nhiên, tài khoản/DB `product_test`
và mật khẩu sinh ngẫu nhiên. Container này được dọn sau phiên test và mỗi ca API
được xóa dữ liệu test trước khi chạy. Test không đọc cấu hình DB của Compose.

Bài integration hai replica tự build
image, tạo network riêng, hai app container và PostgreSQL `16-alpine` với mật khẩu
sinh ngẫu nhiên. Nó kiểm tra DB khởi động muộn, hai replica tạo bảng trên DB trống,
CRUD, 422/404, ghi đồng thời, ba endpoint vận hành, DB mất kết nối và phục hồi,
khởi động lại app và giữ dữ liệu. Tài nguyên test được dọn sau khi chạy.
Có thể chạy riêng integration bằng `python tests/test_integration.py`.

TV3 có thể dùng các lệnh sau trong CI với Python 3.12 và Docker Linux đang chạy.

```sh
python -m pip install -r requirements-dev.txt
pytest --cov=app --cov-report=term-missing --cov-fail-under=70
ruff check .
```

Coverage lấy từ phần app chạy trong tiến trình pytest. Bốn bài HTTP trên hai app
container xác nhận thêm hành vi triển khai. Các test dùng PostgreSQL thực tế.

Kết quả chạy tại máy ngày 12/12/2026 trên Windows, Python 3.14.0, PostgreSQL 16
qua Docker là **47 passed** trong **48.45 giây**, coverage `app` **100.00%**
(100 dòng, 0 dòng thiếu), vượt ngưỡng 70%. `ruff check .` báo
`All checks passed!`. Pytest ghi 1 `StarletteDeprecationWarning` về việc dùng
HTTPX trong TestClient. Các con số này lấy từ lần chạy local với các lệnh bên trên.

## CI và phát hành (TV3)

- PR vào `main` chạy hai check `test` và `build-scan-push`. CI chạy Ruff,
  pytest với PostgreSQL 16, smoke test và Trivy. Image phải nhỏ hơn 200 MB
  theo tổng số byte các blob nén trong manifest. Trivy chặn khi có HIGH hoặc CRITICAL.
- Khi push vào `main`, CI đưa cùng digest đã scan lên Docker Hub với tag SHA,
  ký keyless bằng Cosign, đính kèm SBOM SPDX và xác minh cả chữ ký lẫn attestation.
  Job summary ghi kích thước image, số CVE, digest phát hành và thời gian verify.
- Sau khi xác minh, CI cập nhật staging trong `product-gitops` theo tag SHA và
  mở PR `promote/<SHA>` theo digest. Release Manager xác nhận staging Healthy,
  kiểm tra SHA và digest đang chạy rồi duyệt PR production.

### Cấu hình lần đầu

1. TV1 đặt `main` làm nhánh mặc định của `huynhhoang124/product-web` từ mã TV2.
   Mở PR chứa workflow vào `main` để xác nhận hai check xuất hiện.
2. Tạo repository công khai `product-web` trên Docker Hub. Trong GitHub Actions
   của `product-web`, đặt variable `DOCKERHUB_USER` và secrets
   `DOCKERHUB_TOKEN`, `GITOPS_DEPLOY_KEY`, `GITOPS_PR_TOKEN`.
   TV1 cấp deploy key bằng script của repo GitOps và đặt các biến, secret
   trên `product-web`. TV3 cung cấp Docker Hub username, Docker Hub access
   token (Read & Write) và GitHub PAT classic với scope `public_repo` để CI
   mở PR trên repo công khai `huynhhoang124/product-gitops`.
3. Sau khi `.github/CODEOWNERS` có trên `main` và hai check đã chạy,
   chạy `bash scripts/setup-protection.sh` với GitHub CLI đã đăng nhập
   bằng tài khoản có quyền quản trị `product-web`.
4. Lấy thời lượng CI trong giao diện Actions. Dùng Job Summary để ghi số đo
   image, CVE và Cosign verify của mỗi lần chạy.

Các bước test, scan và xác minh chữ ký có thể chạy trước khi cụm K3s sẵn sàng.
Kiểm tra app tự lên staging và đối chiếu digest production cần cụm đang chạy.

Kiểm tra local ngày 12/12/2026 bằng Trivy 0.70.0: image cũ dùng
`python:3.12-slim` bị chặn với 59 phát hiện HIGH. Image dùng
`python:3.12-alpine` nặng khoảng 28,3 MB (nén), có 0 HIGH/CRITICAL và
tạo được SBOM SPDX 2.3. Số liệu này là của lần kiểm tra local.

### Kết quả phát hành trên GitHub Actions

| Commit | CI | Image nén | HIGH / CRITICAL | Bước ký, đính SBOM và xác minh |
| --- | ---: | ---: | ---: | ---: |
| `6962618` | 2 phút 58 giây | 28.290.709 byte | 0 / 0 | 12 giây |
| `489d670` | 3 phút 08 giây | 28.456.831 byte | 0 / 0 | 13 giây |
| `c9e48b2` | 2 phút 44 giây | 28.456.630 byte | 0 / 0 | Chưa trích số đo |

Kích thước lấy từ manifest Docker Hub. Số CVE lấy từ artifact Trivy với
cấu hình bỏ qua CVE chưa có bản vá. Cột cuối tính toàn bộ bước Cosign,
gồm ký image, đính SBOM và xác minh. Thời lượng riêng của `cosign verify`
nằm trong Job Summary.

- `6962618` — [CI](https://github.com/huynhhoang124/product-web/actions/runs/48964473165) · [PR promote #1](https://github.com/huynhhoang124/product-gitops/pull/1)
- `489d670` — [CI](https://github.com/huynhhoang124/product-web/actions/runs/48972464918) · [PR promote #2](https://github.com/huynhhoang124/product-gitops/pull/2)

### Bằng chứng demo TV3

| Tình huống | Kết quả | Bằng chứng |
| --- | --- | --- |
| Test sai | `test` fail, build và GitOps skipped | [PR #14](https://github.com/huynhhoang124/product-web/pull/14) |
| Image có dependency lỗi | Test và smoke test pass, Trivy chặn 7 HIGH, 0 CRITICAL | [PR #18](https://github.com/huynhhoang124/product-web/pull/18) |
| Dependency đã vá | Test, smoke test và Trivy pass, 0 HIGH/CRITICAL | [PR #19](https://github.com/huynhhoang124/product-web/pull/19) |

Hai nhánh `demo/cve` và `demo/cve-fixed` thêm Requests để minh họa cập nhật
dependency. Giữ hai PR làm bằng chứng demo. PR #18 chứa dependency cố ý có CVE.
Trivy đang bật `ignore-unfixed: true`, nên ngưỡng chặn HIGH/CRITICAL áp dụng
cho các phát hiện đã có bản vá.

Cosign 2.6.5 chạy độc lập trên Windows đã xác minh thành công chữ ký và
attestation SPDX của image sau vào ngày 12/12/2026. Binary được kiểm tra
SHA-256 theo checksum của release trước khi chạy.

```powershell
$image = 'docker.io/thanhdat1182005/product-web@sha256:8723f6587aae38e6140a80c57dfd3a207cfc208424c1ff6708201c90cc5d99e3'
$identity = 'https://github.com/huynhhoang124/product-web/.github/workflows/ci.yml@refs/heads/main'
$issuer = 'https://token.actions.githubusercontent.com'
cosign verify --certificate-identity $identity --certificate-oidc-issuer $issuer $image
cosign verify-attestation --type spdxjson --certificate-identity $identity --certificate-oidc-issuer $issuer $image
```

Chứng thư trả về workflow `CI`, trigger `push`, nhánh `main` và commit
`489d670fdbf4b1fbfe8e32537a1d21ba55d2b657`.

### Trình tự demo của Reviewer

1. Mở Checks của PR #14 và chỉ ra test fail khiến các job sau bị bỏ qua.
2. Mở PR #18, vào job `build-scan-push` và bước
   `Scan HIGH and CRITICAL vulnerabilities`. Mở artifact `trivy-report`
   để xem package, CVE và bản vá. Trivy trả exit code 1.
3. Mở PR #19 để đối chiếu bản Requests đã vá, hai check xanh và báo cáo
   Trivy 0 HIGH/CRITICAL.
4. Mở lượt phát hành `489d670`, xem artifact `image-sbom` và bước
   `Sign, attach SBOM and verify`. Dùng hai lệnh Cosign bên trên để
   kiểm tra độc lập cùng digest.
5. Mở PR promote #2 ở repo GitOps, đối chiếu digest và lượt duyệt của
   Release Manager trước khi merge.

Lượt phát hành thứ ba đã pass cả ba job và có báo cáo Trivy 0 HIGH/CRITICAL.
[CI của c9e48b2](https://github.com/huynhhoang124/product-web/actions/runs/48987038208)

Thời gian riêng của `cosign verify` được đo ba lần trực tiếp bằng
Stopwatch trên Windows với Cosign 2.6.5 và digest `8723f658…` bên trên.
Kết quả lần lượt là 3332 ms, 3664 ms và 3186 ms. Cả ba lần thành công.
Đây là số đo tại máy Windows qua Internet, bao gồm thời gian khởi động
tiến trình và truy cập registry, sử dụng cùng cache cục bộ qua các lần chạy.
Các số đo này được thu riêng với thời gian cả bước Cosign trong CI.
abc
Việc chờ phối hợp còn lại là TV1 áp dụng bảo vệ `main` với PR, một approve,
Code Owner và hai check `test`, `build-scan-push`.
demo ngay bao ve abcdcncsdicbas
cdscnasjn
