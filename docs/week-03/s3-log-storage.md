# Week 3 – Tích hợp lưu trữ log Suricata IDS với Amazon S3

- **Môn học:** Cloud Computing đợt 2 – HK1 2026–2027.
- **Sinh viên:** Nguyễn Trọng Thức – 24110349.
- **Hạng mục:** 5 – S3 Log Storage.
- **Ngày triển khai và kiểm thử:** 23–24/12/2026 (UTC).
- **Region:** us-east-1 (N. Virginia).
- **Trạng thái:** Hoàn thành triển khai và kiểm thử kỹ thuật trong phạm vi AWS Learner Lab.

> **Quy ước:** Mốc thời gian dùng UTC, trừ khi ghi giờ Việt Nam (UTC+7). Cửa sổ thời gian biểu diễn theo dạng `[start, end)`: bao gồm thời điểm bắt đầu, không bao gồm thời điểm kết thúc. Các kết quả trong tài liệu được tổng hợp từ những lần kiểm tra đã thực hiện; không phải phép đo mới hoặc cam kết độ tin cậy cho môi trường production thực tế. Thuật ngữ *production* trong tài liệu chỉ chế độ ghi vào prefix alert chính của lab, phân biệt với prefix kiểm thử.

## Mục lục

- [1. Mục tiêu](#1-mục-tiêu)
- [2. Kiến trúc và môi trường triển khai](#2-kiến-trúc-và-môi-trường-triển-khai)
- [3. Danh sách file và quy ước triển khai](#3-danh-sách-file-và-quy-ước-triển-khai)
- [5.1. Kiểm tra S3 Bucket và cấu hình bảo mật](#51-kiểm-tra-s3-bucket-và-cấu-hình-bảo-mật)
- [5.2. Kiểm tra IAM Role và kết nối S3](#52-kiểm-tra-iam-role-và-kết-nối-s3)
- [5.3. Thiết kế cấu trúc lưu trữ](#53-thiết-kế-cấu-trúc-lưu-trữ)
- [5.4. Trích xuất alert, GZIP và SHA-256](#54-trích-xuất-alert-gzip-và-sha-256)
- [5.5. Kiểm thử upload thủ công](#55-kiểm-thử-upload-thủ-công)
- [5.6. Xây dựng Python S3 Uploader](#56-xây-dựng-python-s3-uploader)
- [5.7. Kiểm tra download và phục hồi dữ liệu](#57-kiểm-tra-download-và-phục-hồi-dữ-liệu)
- [5.8. Tự động hóa lưu trữ S3](#58-tự-động-hóa-lưu-trữ-s3)
- [5.9. Kiểm thử End-to-End tự động](#59-kiểm-thử-end-to-end-tự-động)
- [6. Tổng hợp kết quả thực nghiệm](#6-tổng-hợp-kết-quả-thực-nghiệm)
- [7. Vận hành và xử lý sự cố](#7-vận-hành-và-xử-lý-sự-cố)
- [8. Hạn chế và hướng phát triển](#8-hạn-chế-và-hướng-phát-triển)
- [9. Danh sách ảnh minh chứng](#9-danh-sách-ảnh-minh-chứng)
- [10. Kết luận](#10-kết-luận)

## 1. Mục tiêu

Sau khi hoàn thành [CloudWatch Integration](cloudwatch-integration.md), hệ thống Suricata đã phát hiện và gửi các sự kiện alert lên CloudWatch để theo dõi và phân tích tập trung. Hạng mục S3 Log Storage bổ sung một kênh lưu trữ độc lập từ file EVE JSON trên Sensor. Mục đích là lưu các cảnh báo thành tệp nén có cấu trúc, dễ tra cứu theo Sensor và ngày, có thể tải lại để phục vụ phân tích hoặc đối chiếu dữ liệu.

Các mục tiêu cụ thể:

- Sử dụng S3 Bucket có sẵn của Learner Lab, xác minh quyền truy cập và cấu hình bảo mật trước khi ghi dữ liệu.
- Chỉ lưu các event có `event_type = "alert"`, giữ nguyên nội dung bản ghi JSONL cần lưu, không gửi toàn bộ log mạng lên S3.
- Trích xuất theo khoảng thời gian UTC xác định, nén GZIP, tính SHA-256 trước/sau khi nén.
- Tổ chức Object Key theo Sensor, ngày, cửa sổ thời gian và hash của dữ liệu nén.
- Sử dụng Boto3 để upload, xác minh Metadata, SSE-S3, Version ID và S3 checksum; ngăn tạo object/phiên bản trùng lặp trong tình huống đã kiểm thử.
- Thiết kế Scheduler có checkpoint, snapshot, retry, file lock và thời gian chờ grace period.
- Sử dụng Systemd Service và Timer để thực thi tự động mỗi 5 phút, phục hồi backlog sau gián đoạn và tiếp tục từ checkpoint sau reboot.
- Kiểm thử từ HTTP request nội bộ đến alert trên Sensor, CloudWatch và S3; tải object từ S3, giải nén và đối chiếu dữ liệu.
- Lưu toàn bộ source code, cấu hình và ảnh minh chứng cùng repository để có thể kiểm tra lại.

## 2. Kiến trúc và môi trường triển khai

### 2.1. Kiến trúc vận hành

```mermaid
flowchart TD
    subgraph VPC["suricata-vpc – 10.20.0.0/16"]
        subgraph APP["App subnet – 10.20.1.0/24"]
            C["EC2 Client – 10.20.1.10"] -->|HTTP TCP 80| W["EC2 Web Server – 10.20.1.20"]
        end
        subgraph MON["Monitor subnet – 10.20.2.0/24"]
            S["Suricata Sensor – 10.20.2.20, ens5"] --> E["/var/log/suricata/eve.json"]
            S --- H["Health service – TCP 8081"]
            E --> CWAG["CloudWatch Agent – alert only"]
            T["Systemd Timer – 5 phút"] --> U["Systemd Service – oneshot"]
            U --> SCH["scheduled-s3-upload.py"]
            SCH <--> CP["Checkpoint + upload.lock"]
            E --> SCH
            SCH --> P["Pending snapshot – JSONL"]
            P --> UP["upload-alerts-to-s3.py"]
            UP --> G["GZIP + SHA-256 + metadata"]
        end
        W -->|Traffic Mirroring – Direct ENI, VXLAN UDP 4789| S
    end
    CWAG -->|HTTPS 443| CW["Amazon CloudWatch Logs"]
    G -->|HTTPS 443 – conditional write| B["Amazon S3 – suricata-evidence-24110349"]
    CW --> V["Đối chiếu Flow ID, timestamp, SID"]
    B --> V
    E --> V
```

Trong các lần kiểm thử mới nhất, Traffic Mirroring sử dụng Direct ENI làm đích sau khi so sánh với NLB ở hạng mục trước. NLB là phương án đã được triển khai/đánh giá, nhưng không phải tuyến mirror được dùng trong bài kiểm thử S3 cuối cùng. Suricata phát hiện thụ động trên bản sao lưu lượng, không đứng inline để chặn kết nối.

CloudWatch và S3 là hai nhánh thu thập độc lập cùng đọc dữ liệu nguồn trên Sensor. CloudWatch phục vụ quan sát/truy vấn log; S3 lưu các object JSONL.GZ theo cửa sổ thời gian. Scheduler không lấy log từ CloudWatch rồi ghi lại sang S3. Do đó cần đối chiếu giữa ba nơi thay vì giả định chúng luôn đồng bộ.

### 2.2. Thành phần hạ tầng

| Thành phần | Giá trị tại thời điểm lab |
| --- | --- |
| VPC | suricata-vpc, 10.20.0.0/16 |
| App subnet | 10.20.1.0/24 |
| Monitor subnet | 10.20.2.0/24 |
| Client | suricata-client, 10.20.1.10, Amazon Linux 2023 |
| Web Server | suricata-web, 10.20.1.20, nginx, HTTP TCP 80 |
| Sensor | suricata-sensor, 10.20.2.20, Ubuntu 24.04.5 LTS |
| Instance ID của Sensor | `i-0818a0f51591b1f47` |
| Hostname | `ip-10-20-2-20` |
| Capture interface / mode | ens5 / AF_PACKET_DEV |
| IAM | LabRole / LabInstanceProfile |
| Health endpoint | `http://127.0.0.1:8081/health` |
| Nguồn log | `/var/log/suricata/eve.json` |
| Python trên Sensor | 3.12.3 |
| S3 Bucket | `suricata-evidence-24110349` |
| CloudWatch Log Group | `/aws/lab/suricata-ids/alerts` |
| CloudWatch Log Stream | `suricata-sensor-i-0818a0f51591b1f47` |
| Python virtual environment dùng cho S3 | `/opt/suricata/s3-venv` |

Thông tin tài nguyên mang tính thời điểm. Khi triển khai lại lab, cần kiểm tra IP, instance ID, role, Region, tên bucket, đường dẫn log và các giá trị được cấu hình sẵn trong script. Không mở rộng Security Group, tạo IAM user hoặc lưu Access Key trong script để thay cho role của lab.

## 3. Danh sách file và quy ước triển khai

### 3.1. File trong repository và trên Sensor

| File repository | Đường dẫn sau triển khai trên Sensor | Dung lượng |
| --- | --- | ---: |
| [scripts/upload-alerts-to-s3.py](../../scripts/upload-alerts-to-s3.py) | `/opt/suricata/scripts/upload-alerts-to-s3.py` | 11.079 bytes |
| [scripts/scheduled-s3-upload.py](../../scripts/scheduled-s3-upload.py) | `/opt/suricata/scripts/scheduled-s3-upload.py` | 16.884 bytes |
| [sensor/systemd/suricata-s3-upload.service](../../sensor/systemd/suricata-s3-upload.service) | `/etc/systemd/system/suricata-s3-upload.service` | 646 bytes |
| [sensor/systemd/suricata-s3-upload.timer](../../sensor/systemd/suricata-s3-upload.timer) | `/etc/systemd/system/suricata-s3-upload.timer` | 222 bytes |

Các file runtime không đưa vào Git:

- `/var/lib/suricata-s3-upload/checkpoint.json`: trạng thái xử lý, root:root, mode 600.
- `/var/lib/suricata-s3-upload/upload.lock`: file giữ khóa thực thi.
- `/var/lib/suricata-s3-upload/pending/`: snapshot chưa xử lý hoặc chờ retry, thư mục hạn chế quyền truy cập.
- `/opt/suricata/s3-venv/`: thư viện runtime Python cài riêng trên Sensor.

### 3.2. SHA-256 source code đã đối chiếu

| File | SHA-256 |
| --- | --- |
| upload-alerts-to-s3.py | `89d8b5929f4353d463d0b687063c7a6807b12a49bc0435d80518c8821a55f98c` |
| scheduled-s3-upload.py | `397e2bc44a2b03fdaf9e69386c1afe56e0ac54e7b6b0e5c106dcb225f62b8a93` |
| suricata-s3-upload.service | `638bbdcffa49aa3eff809379cd43d5d2a75e678d81d7012fa4ec9dfe893e6336` |
| suricata-s3-upload.timer | `5fedabcbba5e755121f9814bc125699da83ea3ab1e787bc048ded36f9d17f468` |

Cả bốn hash và kích thước file Windows đã được kiểm tra lại sau khi hoàn thành E2E và khớp với phiên bản triển khai trên Sensor. Các file unit Linux sử dụng LF và UTF-8 không BOM; kiểm tra lại hash khi đồng bộ hoặc thay đổi nội dung.

### 3.3. Phân biệt môi trường chạy lệnh

- **Windows PowerShell:** đặt tại `D:\Cloud Computing AWS\suricata-ids`, sử dụng VS Code, AWS CLI, Git, `Get-FileHash`.
- **AWS Session Manager / Sensor:** Linux shell, sử dụng `sudo`, `systemctl`, `journalctl`, `jq`, Python/Boto3.
- **AWS Session Manager / Client:** gửi HTTP request kiểm thử đến Web Server nội bộ của lab.
- **AWS Console:** kiểm tra Bucket, Properties, Permissions, Object và Versions.
- Các khối lệnh bên dưới là lệnh đối chiếu hoặc quy trình tham khảo đã sử dụng tương ứng; không phải script để chạy tuần tự từ đầu trên Sensor đang vận hành. Không reset checkpoint, chạy lại production uploader, tạo object mới hoặc reboot chỉ để xem một ảnh minh chứng.
- Đường dẫn ảnh tương đối tính từ file này tại `docs/week-03/s3-log-storage.md`. Thư mục ảnh: [evidence/week-03/s3-log-storage/screenshots/](../../evidence/week-03/s3-log-storage/screenshots/). Mỗi ảnh được đặt tại phần nội dung tương ứng.

## 5.1. Kiểm tra S3 Bucket và cấu hình bảo mật

### 5.1.1. Xác nhận Bucket có sẵn

Sử dụng Bucket `suricata-evidence-24110349` đã được tạo ở Week 1. Không tạo Bucket thay thế, tránh sai Region hoặc làm mất dữ liệu kiểm thử trước đó. Tại thời điểm baseline, Bucket có object `week1-test.txt` dung lượng 37 bytes; đây không phải object lưu alert production.

Mở AWS Console tại Region us-east-1, vào Amazon S3 → chọn Bucket → kiểm tra danh sách object và thuộc tính Bucket. Có thể kiểm tra qua AWS CLI trên Windows khi đã cấu hình phiên Lab còn hiệu lực:

```powershell
$Bucket = "suricata-evidence-24110349"
aws s3api head-bucket --bucket $Bucket --region us-east-1
aws s3api get-bucket-location --bucket $Bucket
aws s3api list-objects-v2 --bucket $Bucket --query 'Contents[].{Key:Key,Size:Size}'
```

<a id="evidence-01"></a>

![Ảnh 01 – Kiểm tra S3 Bucket đã tồn tại trước khi tích hợp.](../../evidence/week-03/s3-log-storage/screenshots/01-s3-existing-bucket-verification.png)

*Ảnh 01 – Kiểm tra S3 Bucket đã tồn tại trước khi tích hợp.*

<a id="evidence-02"></a>

![Ảnh 02 – Truy vấn cấu hình bảo mật S3 qua AWS CLI.](../../evidence/week-03/s3-log-storage/screenshots/02-s3-bucket-security-cli.png)

*Ảnh 02 – Truy vấn cấu hình bảo mật S3 qua AWS CLI.*

<a id="evidence-03"></a>

![Ảnh 03 – Danh sách object ban đầu, phân biệt object Week 1 với dữ liệu alert.](../../evidence/week-03/s3-log-storage/screenshots/03-s3-bucket-existing-objects.png)

*Ảnh 03 – Danh sách object ban đầu, phân biệt object Week 1 với dữ liệu alert.*

### 5.1.2. Versioning, Encryption và Public Access

| Thuộc tính | Kết quả xác nhận |
| --- | --- |
| Bucket Versioning | Enabled |
| Default Encryption | SSE-S3 (AES256) |
| Block Public Access | Bật cả bốn tùy chọn chặn public |
| Storage Class của object kiểm thử | STANDARD |
| Object Lock | Không xác nhận được do quyền Learner Lab hạn chế; không tuyên bố Bucket có WORM |

```powershell
aws s3api get-bucket-versioning --bucket $Bucket
aws s3api get-bucket-encryption --bucket $Bucket
aws s3api get-public-access-block --bucket $Bucket
```

Versioning hỗ trợ giữ lại các phiên bản khi object được thay đổi nhưng tự nó không ngăn việc ghi đè. Vì vậy ở phần automation sẽ kết hợp Object Key xác định, kiểm tra object hiện có và conditional write. SSE-S3 là mã hóa ở phía S3; đây không phải cơ chế checksum hay bằng chứng toàn vẹn dữ liệu. Việc chặn public access không thay cho kiểm soát IAM nội bộ.

<a id="evidence-04a"></a>

![Ảnh 04a – Bucket Versioning được bật.](../../evidence/week-03/s3-log-storage/screenshots/04a-s3-bucket-versioning.png)

*Ảnh 04a – Bucket Versioning được bật.*

<a id="evidence-04b"></a>

![Ảnh 04b – Default Encryption sử dụng SSE-S3.](../../evidence/week-03/s3-log-storage/screenshots/04b-s3-bucket-encryption.png)

*Ảnh 04b – Default Encryption sử dụng SSE-S3.*

<a id="evidence-05"></a>

![Ảnh 05 – Cấu hình Block Public Access của Bucket.](../../evidence/week-03/s3-log-storage/screenshots/05-s3-bucket-public-access-block.png)

*Ảnh 05 – Cấu hình Block Public Access của Bucket.*

**Kết quả:** Bucket, versioning, encryption và cấu hình chặn public đáp ứng yêu cầu lab. Do không có đủ quyền kiểm tra Object Lock, phần yêu cầu chống ghi đè được kiểm thử bằng conditional write, không tuyên bố đã triển khai lưu trữ bất biến.

## 5.2. Kiểm tra IAM Role và kết nối S3

### 5.2.1. Xác minh quyền EC2

Sensor sử dụng LabRole thông qua LabInstanceProfile. Không đưa AWS Access Key, Secret Key hoặc Session Token vào source code. Khi chạy Boto3 trên EC2, sử dụng credential provider chain có sẵn của SDK, xác minh provider và IAM identity trước khi sử dụng.

<a id="evidence-06"></a>

![Ảnh 06 – Xác minh IAM Role gắn với EC2 Sensor.](../../evidence/week-03/s3-log-storage/screenshots/06-sensor-iam-role-verification.png)

*Ảnh 06 – Xác minh IAM Role gắn với EC2 Sensor.*

<a id="evidence-07"></a>

![Ảnh 07 – Xác minh IAM Instance Profile của Sensor.](../../evidence/week-03/s3-log-storage/screenshots/07-sensor-instance-profile-verification.png)

*Ảnh 07 – Xác minh IAM Instance Profile của Sensor.*

### 5.2.2. Kiểm tra công cụ và kết nối endpoint

Tại giai đoạn đầu, Sensor có Python 3.12.3 và Boto3/Botocore hệ thống 1.34.46; không có AWS CLI trên Sensor. Có thể thực hiện các thao tác S3 bằng Boto3 mà không cần cài AWS CLI. AWS CLI trên Windows được sử dụng cho các bước quản lý từ repository.

```bash
python3 --version
command -v aws || true
python3 -c 'import boto3,botocore; print(boto3.__version__,botocore.__version__)'
curl -I --max-time 5 https://s3.us-east-1.amazonaws.com/
```

Kết nối HTTPS tới endpoint cho thấy đường mạng/DNS/TLS hoạt động khi có phản hồi, nhưng không thay cho kiểm tra quyền trên Bucket. Dùng Boto3 để xác minh có thể truy cập đúng Bucket.

<a id="evidence-08"></a>

![Ảnh 08 – Kiểm tra AWS CLI, Python và Boto3 trên Sensor.](../../evidence/week-03/s3-log-storage/screenshots/08-sensor-aws-cli-python-boto3-verification.png)

*Ảnh 08 – Kiểm tra AWS CLI, Python và Boto3 trên Sensor.*

<a id="evidence-09"></a>

![Ảnh 09 – Kiểm tra kết nối endpoint S3.](../../evidence/week-03/s3-log-storage/screenshots/09-sensor-s3-endpoint-connectivity.png)

*Ảnh 09 – Kiểm tra kết nối endpoint S3.*

### 5.2.3. Xác thực qua SDK

```bash
python3 - <<'PY'
import boto3
session = boto3.Session(region_name="us-east-1")
credentials = session.get_credentials()
print("Credential provider:", credentials.method if credentials else None)
sts = session.client("sts")
print("IAM ARN:", sts.get_caller_identity()["Arn"])
s3 = session.client("s3")
bucket = "suricata-evidence-24110349"
print("Head status:", s3.head_bucket(Bucket=bucket)["ResponseMetadata"]["HTTPStatusCode"])
print("List status:", s3.list_objects_v2(Bucket=bucket, MaxKeys=1)["ResponseMetadata"]["HTTPStatusCode"])
PY
```

Kết quả kiểm tra thực tế: truy cập Bucket và liệt kê object thành công (HTTP 200); đã kiểm tra cả môi trường người dùng và root trên Sensor. Việc đọc/ghi thực tế của uploader được xác minh ở các bước sau.

<a id="evidence-10a"></a>

![Ảnh 10a – Đối chiếu IAM identity và nguồn credential trên Sensor.](../../evidence/week-03/s3-log-storage/screenshots/10a-sensor-iam-identity-verification.png)

*Ảnh 10a – Đối chiếu IAM identity và nguồn credential trên Sensor.*

<a id="evidence-10b"></a>

![Ảnh 10b – Xác minh khả năng truy cập Bucket qua AWS SDK.](../../evidence/week-03/s3-log-storage/screenshots/10b-sensor-s3-access-verification.png)

*Ảnh 10b – Xác minh khả năng truy cập Bucket qua AWS SDK.*

## 5.3. Thiết kế cấu trúc lưu trữ

### 5.3.1. Phân chia prefix

```text
suricata-evidence-24110349/
├── week1-test.txt
└── suricata/
    ├── alerts/
    │   └── sensor=<instance-id>/
    │       └── year=YYYY/month=MM/day=DD/
    │           └── alerts-<start>-<end>-<compressed-sha256>.jsonl.gz
    └── tests/
        ├── manual-upload/
        ├── script-upload/
        ├── script-deploy/
        └── conditional-write/
```

| Prefix | Vai trò |
| --- | --- |
| `suricata/alerts/` | Alert production của Scheduler |
| `suricata/tests/manual-upload/` | Upload thủ công bộ dữ liệu lịch sử |
| `suricata/tests/script-upload/` | Kiểm thử Python uploader |
| `suricata/tests/script-deploy/` | Trung chuyển code có hash khi triển khai từ Windows |
| `suricata/tests/conditional-write/` | Object kiểm thử chống ghi đè |

Tại thời điểm kiểm tra đầu tiên, prefix mục tiêu `suricata/` chưa có object. Tách prefix giúp kết quả thống kê production không bị trộn với object thử nghiệm, file staging và dữ liệu lịch sử.

Ví dụ cấu trúc Object Key production:

```text
suricata/alerts/sensor=i-0818a0f51591b1f47/
year=2026/month=12/day=24/
alerts-20261224T002500Z-20261224T003000Z-<full-compressed-sha256>.jsonl.gz
```

Ngày partition lấy theo cửa sổ UTC. Tên object chứa start/end và SHA-256 đầy đủ của dữ liệu nén để định danh nội dung. Mỗi cửa sổ production nằm trong một ngày UTC (cho phép end đúng nửa đêm ngày kế tiếp); không đặt nhiều cửa sổ khác nhau dưới cùng một key.

<a id="evidence-11"></a>

![Ảnh 11 – Baseline prefix S3 trước khi bắt đầu lưu dữ liệu Suricata.](../../evidence/week-03/s3-log-storage/screenshots/11-s3-target-prefix-baseline.png)

*Ảnh 11 – Baseline prefix S3 trước khi bắt đầu lưu dữ liệu Suricata.*

## 5.4. Trích xuất alert, GZIP và SHA-256

### 5.4.1. Kiểm tra file nguồn và dữ liệu lịch sử

File EVE JSON lưu nhiều loại event (alert, flow, HTTP, stats và các loại khác tùy cấu hình). Mỗi dòng là một bản ghi JSON. Kiểm tra file nguồn trước khi xử lý:

```bash
sudo stat /var/log/suricata/eve.json
sudo jq -c 'select(.event_type == "alert")' /var/log/suricata/eve.json | tail -n 3
```

Bộ dữ liệu lịch sử được cố định theo khoảng:

- Start: `2026-12-17T00:00:00Z`.
- End: `2026-12-23T15:20:00Z` (không bao gồm end).
- Tổng event quan sát được trong khoảng: 4.632.
- Tổng alert trích xuất: 74.
- Loại bỏ khỏi tập gửi: 4.558 event không phải alert, giảm 98,40% **theo số lượng bản ghi**, không phải tỷ lệ dung lượng hoặc chi phí.

| SID | Số alert |
| --- | ---: |
| 2100498 | 61 |
| 2210010 | 6 |
| 2210044 | 5 |
| 2221010 | 1 |
| 2002825 | 1 |
| **Tổng** | **74** |

Dữ liệu trích xuất giữ nguyên bản ghi JSONL theo thứ tự file nguồn, không tái serialize bằng bộ lọc trình bày như jq. File dùng trong lần thử: `/home/ssm-user/suricata-s3-export.uUN9kk/alerts-20261217T000000Z-20261223T152000Z.jsonl`. Khoảng lịch sử này được sử dụng làm fixture kiểm thử manual và uploader, không mặc định đã backfill vào prefix production.

<a id="evidence-12"></a>

![Ảnh 12 – Kiểm tra file EVE JSON nguồn trên Sensor.](../../evidence/week-03/s3-log-storage/screenshots/12-sensor-source-log-verification.png)

*Ảnh 12 – Kiểm tra file EVE JSON nguồn trên Sensor.*

<a id="evidence-13"></a>

![Ảnh 13 – Xác minh số alert sau khi trích xuất trong khoảng thời gian cố định.](../../evidence/week-03/s3-log-storage/screenshots/13-sensor-alert-export-verification.png)

*Ảnh 13 – Xác minh số alert sau khi trích xuất trong khoảng thời gian cố định.*

<a id="evidence-14"></a>

![Ảnh 14 – Mẫu bản ghi alert JSONL đã trích xuất.](../../evidence/week-03/s3-log-storage/screenshots/14-sensor-exported-alert-sample.png)

*Ảnh 14 – Mẫu bản ghi alert JSONL đã trích xuất.*

### 5.4.2. Nén GZIP thủ công và kiểm tra SHA-256

Thực hiện trên file export đã tạo, không nén trực tiếp file EVE JSON đang được Suricata ghi. Lệnh `gzip -n -k` giữ file gốc và không lưu tên/timestamp file gốc vào header GZIP; khi tái kiểm thử trên cùng path đã có output, kiểm tra file hiện hữu trước để không ghi đè ngoài ý muốn.

```bash
EXPORT=/home/ssm-user/suricata-s3-export.uUN9kk/alerts-20261217T000000Z-20261223T152000Z.jsonl
# Lần tạo file nén ban đầu:
gzip -n -k "$EXPORT"
gzip -t "$EXPORT.gz"
wc -l "$EXPORT"
stat -c '%n %s bytes' "$EXPORT" "$EXPORT.gz"
sha256sum "$EXPORT" "$EXPORT.gz"
```

| Chỉ số | Kết quả GZIP thủ công |
| --- | ---: |
| Số alert | 74 |
| Kích thước JSONL ban đầu | 67.577 bytes |
| Kích thước GZIP | 4.367 bytes |
| Dung lượng giảm | 63.210 bytes |
| Tỷ lệ giảm | 93,54% |
| Tỷ lệ nén | 15,47:1 |

Công thức:

- Saved size = Original size − Compressed size.
- Size reduction (%) = Saved size / Original size × 100.
- Compression ratio = Original size / Compressed size.

Hash dữ liệu gốc:

```text
c1effaab24a78bf9abcdc6373258c178e175af4f47bcf3a55d6984473ea9b785
```

Hash dữ liệu nén bằng GZIP CLI:

```text
91d7e8e6fe65d14be083ee3f879b1e5c6bd260f660d8066e4b304d3252ba17b6
```

Hash của GZIP phụ thuộc cách nén và các tham số. Hai chương trình nén có thể tạo byte GZIP khác nhau nhưng giải nén ra dữ liệu gốc giống nhau; vì vậy kiểm tra cả hash nén và hash dữ liệu gốc.

<a id="evidence-15"></a>

![Ảnh 15 – Thống kê hiệu quả nén GZIP của 74 alert lịch sử.](../../evidence/week-03/s3-log-storage/screenshots/15-sensor-gzip-compression-statistics.png)

*Ảnh 15 – Thống kê hiệu quả nén GZIP của 74 alert lịch sử.*

<a id="evidence-16"></a>

![Ảnh 16 – Xác minh GZIP hợp lệ và SHA-256 của dữ liệu trước/sau nén.](../../evidence/week-03/s3-log-storage/screenshots/16-sensor-gzip-sha256-integrity-verification.png)

*Ảnh 16 – Xác minh GZIP hợp lệ và SHA-256 của dữ liệu trước/sau nén.*

## 5.5. Kiểm thử upload thủ công

### 5.5.1. Gửi object thử nghiệm bằng SDK

Từ Sensor sử dụng Boto3 và IAM Role để thực hiện PutObject với file GZIP đã tạo. Object được ghi riêng vào:

```text
suricata/tests/manual-upload/
alerts-20261217T000000Z-20261223T152000Z-91d7e8e6fe65d14b.jsonl.gz
```

Các thông tin cần sử dụng trong lần upload:

- ContentType: `application/gzip`.
- ServerSideEncryption: `AES256`.
- Storage Class: STANDARD.
- ChecksumSHA256: biểu diễn Base64 của 32 byte SHA-256 của file nén (không phải Base64 của chuỗi hex).
- User Metadata để theo dõi sensor, khoảng thời gian, số alert, định dạng, kiểu nén và hash.

Kết quả thực tế:

| Thuộc tính | Giá trị |
| --- | --- |
| HTTP Status | 200 |
| Kích thước | 4.367 bytes |
| Version ID | `VMnZDPWOXk3DP7TD4FROafYwKvR_zYam` |
| ETag | `adf917ff31622bbc71cdd4baf6b7b4f3` |
| Encryption | AES256 |
| Last modified | 2026-12-23 17:44:21 UTC |
| Checksum SHA-256 (Base64) | `kdfo5v5l0Uvgg+4/h5seXGvSYPZg2AZuSzBNMlK6F7Y=` |

<a id="evidence-17"></a>

![Ảnh 17 – Kết quả gửi object thử nghiệm thủ công từ Sensor.](../../evidence/week-03/s3-log-storage/screenshots/17-sensor-s3-manual-upload-result.png)

*Ảnh 17 – Kết quả gửi object thử nghiệm thủ công từ Sensor.*

<a id="evidence-18"></a>

![Ảnh 18 – HeadObject xác minh Metadata và thuộc tính của object vừa upload.](../../evidence/week-03/s3-log-storage/screenshots/18-sensor-s3-object-metadata-verification.png)

*Ảnh 18 – HeadObject xác minh Metadata và thuộc tính của object vừa upload.*

### 5.5.2. Đối chiếu thông qua AWS Console

Vào S3 Bucket, mở prefix manual-upload, chọn đúng object và xem Overview, Properties, Encryption, Checksum, User-defined metadata và Versions. Trạng thái HTTP 200 của PutObject chỉ chứng minh thao tác ghi thành công; cần HeadObject và download độc lập để xác nhận dữ liệu.

<a id="evidence-19"></a>

![Ảnh 19 – Object alert đã xuất hiện trong S3 Console.](../../evidence/week-03/s3-log-storage/screenshots/19-s3-uploaded-alert-object-console.png)

*Ảnh 19 – Object alert đã xuất hiện trong S3 Console.*

<a id="evidence-20"></a>

![Ảnh 20 – Thuộc tính chung của object lưu thử nghiệm.](../../evidence/week-03/s3-log-storage/screenshots/20-s3-alert-object-properties.png)

*Ảnh 20 – Thuộc tính chung của object lưu thử nghiệm.*

<a id="evidence-20a"></a>

![Ảnh 20a – Overview của object GZIP trên S3.](../../evidence/week-03/s3-log-storage/screenshots/20a-s3-alert-object-overview.png)

*Ảnh 20a – Overview của object GZIP trên S3.*

<a id="evidence-20b"></a>

![Ảnh 20b – Thông tin encryption và checksum.](../../evidence/week-03/s3-log-storage/screenshots/20b-s3-alert-object-encryption-checksum.png)

*Ảnh 20b – Thông tin encryption và checksum.*

<a id="evidence-21"></a>

![Ảnh 21 – User Metadata của object.](../../evidence/week-03/s3-log-storage/screenshots/21-s3-alert-object-user-metadata.png)

*Ảnh 21 – User Metadata của object.*

<a id="evidence-22"></a>

![Ảnh 22 – Version ID của object khi Bucket bật Versioning.](../../evidence/week-03/s3-log-storage/screenshots/22-s3-alert-object-version-verification.png)

*Ảnh 22 – Version ID của object khi Bucket bật Versioning.*

**Kết quả:** upload thủ công thành công, metadata và mã hóa phù hợp cấu hình. Đây là bằng chứng kết nối và lưu trữ ban đầu, chưa chứng minh khả năng tự động hóa hoặc chống ghi đè khi có nhiều writer.

## 5.6. Xây dựng Python S3 Uploader

### 5.6.1. Thiết kế script

Source code chính: [upload-alerts-to-s3.py](../../scripts/upload-alerts-to-s3.py).

Script thực hiện:

1. Đọc tham số thời gian start/end, loại trừ khoảng thời gian không hợp lệ.
2. Đọc dữ liệu alert từ nguồn JSONL trong giới hạn file tại thời điểm đọc; lọc `start <= timestamp < end`.
3. Kiểm tra số bản ghi khi có tham số `--expected-count`.
4. Tạo dữ liệu GZIP có thể tái lập bằng Python GzipFile với level 9, filename rỗng và mtime bằng 0.
5. Tính SHA-256 của dữ liệu gốc và nén, kiểm tra giải nén.
6. Xây dựng key phù hợp với chế độ test hoặc production.
7. Dry-run chỉ hiển thị kết quả; không PutObject.
8. Kiểm tra object hiện có bằng HeadObject (ChecksumMode=ENABLED); nếu toàn bộ thuộc tính cần thiết khớp thì SKIP.
9. Nếu cần upload, dùng SSE-S3, checksum, Metadata và conditional write khi SDK hỗ trợ. Production yêu cầu SDK hỗ trợ `IfNoneMatch="*"`. Khi nhận HTTP 412, kiểm tra lại object hiện hữu trước khi kết luận thành công.
10. Xác minh object sau upload và trả exit code phù hợp; không tạo object cho tập alert rỗng.

| Tham số | Ý nghĩa |
| --- | --- |
| `--source` | Nguồn log; mặc định `/var/log/suricata/eve.json`; khi chạy Scheduler là snapshot |
| `--start`, `--end` | Khoảng thời gian ISO UTC bắt buộc |
| `--dry-run` | Kiểm tra trích xuất và nén, không gửi S3 |
| `--production` | Ghi vào prefix production; không có cờ này dùng prefix test |
| `--expected-count` | So sánh số alert thực tế với số dự kiến khi kiểm thử |

Metadata quan trọng: `source`, `sensor-id`, `event-type`, `alert-count`, `format`, `compression`, `sha256`, `original-sha256`, `start-time`, `end-time`. ETag được ghi nhận để nhận dạng phiên bản trong các lần đối chiếu, không được dùng thay thế SHA-256.

### 5.6.2. Xác minh mã nguồn và triển khai

Trên Windows, kiểm tra cú pháp và kích thước/hash của script:

```powershell
python -m py_compile .\scripts\upload-alerts-to-s3.py
Get-Item .\scripts\upload-alerts-to-s3.py
Get-FileHash .\scripts\upload-alerts-to-s3.py -Algorithm SHA256
```

Script có dung lượng 11.079 bytes, SHA-256 như mục 3.2. Trong lab, sử dụng prefix `suricata/tests/script-deploy/<full-sha256>/upload-alerts-to-s3.py` làm nơi trung chuyển từ Windows; Sensor đọc về bằng SDK, xác minh hash trước khi cài đặt vào `/opt/suricata/scripts/` với owner root:root, mode 755.

```bash
sudo stat -c '%U:%G %a %s %n' /opt/suricata/scripts/upload-alerts-to-s3.py
sudo sha256sum /opt/suricata/scripts/upload-alerts-to-s3.py
sudo python3 -m py_compile /opt/suricata/scripts/upload-alerts-to-s3.py
```

<a id="evidence-23"></a>

![Ảnh 23 – Kiểm tra cú pháp Python và source code trên Windows.](../../evidence/week-03/s3-log-storage/screenshots/23-windows-s3-upload-script-validation.png)

*Ảnh 23 – Kiểm tra cú pháp Python và source code trên Windows.*

<a id="evidence-24"></a>

![Ảnh 24 – Đối chiếu file trung chuyển và SHA-256 sau khi tải về Sensor.](../../evidence/week-03/s3-log-storage/screenshots/24-sensor-s3-upload-script-transfer-verification.png)

*Ảnh 24 – Đối chiếu file trung chuyển và SHA-256 sau khi tải về Sensor.*

<a id="evidence-25"></a>

![Ảnh 25 – Cài đặt uploader vào thư mục scripts trên Sensor.](../../evidence/week-03/s3-log-storage/screenshots/25-sensor-s3-upload-script-installation.png)

*Ảnh 25 – Cài đặt uploader vào thư mục scripts trên Sensor.*

### 5.6.3. Dry-run dữ liệu lịch sử

```bash
sudo python3 /opt/suricata/scripts/upload-alerts-to-s3.py \
  --start 2026-12-17T00:00:00Z \
  --end 2026-12-23T15:20:00Z \
  --expected-count 74 --dry-run
```

Kết quả thực nghiệm của Python GZIP: 74 alert, dữ liệu gốc 67.577 bytes và dữ liệu nén 4.113 bytes; giảm 63.464 bytes (93,91%), tỷ lệ 16,43:1. SHA-256 gốc giống file export thủ công. SHA-256 nén:

```text
c083db139a18e4855a986071c627341fb7ffeffe0d91ae5d1270e26f4b8405a8
```

Xuất hiện sự khác nhau về kích thước GZIP CLI (4.367 bytes) và Python GZIP (4.113 bytes) do cách/cấu hình nén; không có sự thay đổi dữ liệu gốc. Không khẳng định Python luôn cho kích thước nhỏ hơn ở mọi tập log.

<a id="evidence-26"></a>

![Ảnh 26 – Dry-run uploader: trích xuất, nén, tính hash mà không upload.](../../evidence/week-03/s3-log-storage/screenshots/26-sensor-s3-upload-script-dry-run.png)

*Ảnh 26 – Dry-run uploader: trích xuất, nén, tính hash mà không upload.*

### 5.6.4. Upload chế độ test, chống trùng lặp và tập rỗng

Lần upload thực tế dùng cùng start/end/expected-count nhưng bỏ `--dry-run` và không thêm `--production`; object được ghi vào `suricata/tests/script-upload/` với full compressed SHA-256 ở tên file.

| Thuộc tính | Kết quả |
| --- | --- |
| Prefix | suricata/tests/script-upload/ |
| Số alert | 74 |
| Compressed size | 4.113 bytes |
| Version ID | `YFzQ0fdGRytDdv4gBQKih5QL2ezRVR24` |
| Last modified | 2026-12-23 18:07:04 UTC |
| Upload lần đầu | Thành công |
| Upload lặp lại | SKIP object đã tồn tại và được xác minh |
| Object versions sau khi thử lại | 1 |
| Cửa sổ không có alert | Exit code 0, không tạo object rỗng |

Ở thời điểm này Boto3 hệ thống chưa hỗ trợ tham số IfNoneMatch trong model PutObject. Kiểm thử prefix test sử dụng đường chạy tương thích một writer và có cảnh báo; khả năng conditional write thực sự được xác minh ở mục 5.8 sau khi nâng SDK trong venv. Không dùng kết quả SKIP tuần tự này để khẳng định đã giải quyết race condition.

<a id="evidence-27"></a>

![Ảnh 27 – Upload thử nghiệm bằng Python uploader.](../../evidence/week-03/s3-log-storage/screenshots/27-sensor-s3-python-script-upload-result.png)

*Ảnh 27 – Upload thử nghiệm bằng Python uploader.*

<a id="evidence-28"></a>

![Ảnh 28 – Kiểm tra nhánh nhận biết object đã tồn tại, ngăn upload trùng lặp.](../../evidence/week-03/s3-log-storage/screenshots/28-sensor-s3-duplicate-upload-prevention.png)

*Ảnh 28 – Kiểm tra nhánh nhận biết object đã tồn tại, ngăn upload trùng lặp.*

<a id="evidence-29"></a>

![Ảnh 29 – Chạy lại uploader, xác nhận không tạo thêm phiên bản.](../../evidence/week-03/s3-log-storage/screenshots/29-sensor-s3-repeated-upload-verification.png)

*Ảnh 29 – Chạy lại uploader, xác nhận không tạo thêm phiên bản.*

<a id="evidence-30"></a>

![Ảnh 30 – Kiểm tra tập alert rỗng: bỏ qua upload mà vẫn trả thành công.](../../evidence/week-03/s3-log-storage/screenshots/30-sensor-s3-empty-alert-handling.png)

*Ảnh 30 – Kiểm tra tập alert rỗng: bỏ qua upload mà vẫn trả thành công.*

<a id="evidence-31"></a>

![Ảnh 31 – Đối chiếu object do script tạo trên S3.](../../evidence/week-03/s3-log-storage/screenshots/31-s3-script-upload-object-verification.png)

*Ảnh 31 – Đối chiếu object do script tạo trên S3.*

<a id="evidence-32"></a>

![Ảnh 32 – Xác minh Version ID và lịch sử phiên bản sau kiểm thử lặp lại.](../../evidence/week-03/s3-log-storage/screenshots/32-s3-script-upload-version-verification.png)

*Ảnh 32 – Xác minh Version ID và lịch sử phiên bản sau kiểm thử lặp lại.*

## 5.7. Kiểm tra download và phục hồi dữ liệu

Tải lại hai object kiểm thử (manual-upload và script-upload), đối chiếu kích thước, SHA-256 hex và checksum Base64. Giải nén GZIP, so sánh với file export ban đầu bằng hash và so sánh byte. Không chỉ so sánh ETag hoặc tổng số dòng.

| Đối tượng | GZIP CLI manual | Python uploader |
| --- | ---: | ---: |
| Kích thước file nén tải về | 4.367 bytes | 4.113 bytes |
| Kích thước sau giải nén | 67.577 bytes | 67.577 bytes |
| Số alert sau giải nén | 74 | 74 |
| Original SHA-256 | Khớp | Khớp |
| Compressed SHA-256 / S3 checksum | Khớp | Khớp |
| So sánh dữ liệu gốc bằng byte | PASS | PASS |

Lệnh minh họa cách kiểm tra file đã download (thay đường dẫn bằng file thực tế của phiên kiểm thử, không ghi vào log nguồn):

```bash
gzip -t /path/to/downloaded.jsonl.gz
gzip -dc /path/to/downloaded.jsonl.gz > /path/to/restored.jsonl
sha256sum /path/to/downloaded.jsonl.gz /path/to/restored.jsonl
cmp /path/to/restored.jsonl "$EXPORT"
wc -l /path/to/restored.jsonl
```

<a id="evidence-33"></a>

![Ảnh 33 – Kiểm tra checksum của object tải lại từ S3.](../../evidence/week-03/s3-log-storage/screenshots/33-s3-alert-download-checksum-verification.png)

*Ảnh 33 – Kiểm tra checksum của object tải lại từ S3.*

<a id="evidence-34"></a>

![Ảnh 34 – So sánh JSONL phục hồi với dữ liệu xuất ban đầu.](../../evidence/week-03/s3-log-storage/screenshots/34-s3-restored-jsonl-integrity-verification.png)

*Ảnh 34 – So sánh JSONL phục hồi với dữ liệu xuất ban đầu.*

<a id="evidence-35"></a>

![Ảnh 35 – Đối chiếu số lượng alert và các nhóm SID sau khi phục hồi.](../../evidence/week-03/s3-log-storage/screenshots/35-s3-restored-alert-statistics-verification.png)

*Ảnh 35 – Đối chiếu số lượng alert và các nhóm SID sau khi phục hồi.*

**Kết quả:** Cả hai object thử nghiệm phục hồi đúng 74 bản ghi và giống từng byte với file export. Đây là nền tảng cho việc sử dụng uploader trong Scheduler.

## 5.8. Tự động hóa lưu trữ S3

### 5.8.1. Thiết kế Scheduler

Mục tiêu là không cần sinh viên đăng nhập Sensor để chạy uploader định kỳ. Scheduler xử lý các cửa sổ thời gian cố định 5 phút; chỉ lấy cửa sổ đã kết thúc và qua thời gian chờ grace period. Nếu Sensor hoặc Lab bị gián đoạn, khi chạy lại đọc checkpoint và tiếp tục các cửa sổ chưa xử lý.

```mermaid
flowchart TD
    A["Systemd Timer hoặc thao tác kiểm thử có chủ đích"] --> B["Lấy file lock"]
    B --> C{"Đã có instance giữ lock?"}
    C -->|Có| X["SKIP – exit 0"]
    C -->|Không| D["Đọc và xác minh checkpoint, nguồn log"]
    D --> E["Tính eligible end và số window"]
    E --> F{"Dry-run?"}
    F -->|Có| P["In kế hoạch, không upload / không cập nhật checkpoint"]
    F -->|Không| G{"Còn window trong batch?"}
    G -->|Không| Q["Kết thúc và giải phóng lock"]
    G -->|Có| H["Tạo hoặc tái sử dụng snapshot"]
    H --> I["Gọi uploader production"]
    I --> J{"Uploader thành công?"}
    J -->|Không| R["Giữ checkpoint và snapshot – báo lỗi, retry lần sau"]
    J -->|Có| K["Cập nhật checkpoint atomically"]
    K --> L["Xóa snapshot đã xử lý"]
    L --> G
```

| Tham số | Giá trị |
| --- | --- |
| Window seconds | 300 giây |
| Grace seconds | 120 giây |
| Max windows / execution | 12 |
| Uploader timeout | 180 giây cho mỗi lần gọi |
| Timer | Mỗi 5 phút UTC |
| Checkpoint | `/var/lib/suricata-s3-upload/checkpoint.json` |
| Pending directory | `/var/lib/suricata-s3-upload/pending/` |
| File lock | `/var/lib/suricata-s3-upload/upload.lock` |

Giới hạn 12 cửa sổ tương ứng tối đa 60 phút **thời gian dữ liệu** mỗi lần chạy; không có nghĩa mỗi lần upload chạy 60 phút. Nếu có backlog, mỗi lần chạy xử lý tuần tự tối đa 12 cửa sổ, còn lại được xử lý ở các kỳ sau. Không bỏ qua khoảng trống vì cửa sổ rỗng vẫn là một lần xử lý hợp lệ.

### 5.8.2. Kiểm tra điều kiện vận hành

Kiểm tra Python, SDK, file nguồn, quyền truy cập S3, Suricata/Health/CloudWatch, dung lượng đĩa và log rotation:

```bash
systemctl is-active suricata.service suricata-health.service amazon-cloudwatch-agent.service
curl -i --max-time 5 http://127.0.0.1:8081/health
sudo stat -c 'Device=%d Inode=%i Size=%s Modified=%y' /var/log/suricata/eve.json
df -h /
systemctl status logrotate.timer --no-pager
sudo grep -R -n 'suricata' /etc/logrotate.conf /etc/logrotate.d/ || true
sudo grep -n 'rotate-interval' /etc/suricata/suricata.yaml || true
```

Kết quả: tại thời điểm kiểm tra, phân vùng gốc khoảng 23 GB, còn khoảng 20 GB (13% sử dụng); không tìm thấy cấu hình logrotate riêng của Suricata hoặc rotate-interval tương ứng trong lần kiểm tra, nhưng global `logrotate.timer` đang bật. Không kết luận log không bao giờ bị xoay vòng. Script được thiết kế kiểm tra device/inode/size để dừng khi phát hiện nguồn không còn phù hợp, thay vì tiếp tục silently.

<a id="evidence-36"></a>

![Ảnh 36 – Kiểm tra điều kiện cần trước khi tự động hóa.](../../evidence/week-03/s3-log-storage/screenshots/36-sensor-s3-automation-prerequisites.png)

*Ảnh 36 – Kiểm tra điều kiện cần trước khi tự động hóa.*

<a id="evidence-37"></a>

![Ảnh 37 – Kiểm tra khả năng log rotation và trạng thái hệ thống file.](../../evidence/week-03/s3-log-storage/screenshots/37-sensor-suricata-log-rotation-inspection.png)

*Ảnh 37 – Kiểm tra khả năng log rotation và trạng thái hệ thống file.*

### 5.8.3. Python Virtual Environment và Boto3 production

SDK mặc định 1.34.46 không có IfNoneMatch trong operation model của PutObject. Để bảo vệ production khi ghi trùng, cài venv riêng mà không nâng cấp Boto3 hệ thống của Ubuntu hoặc ảnh hưởng các dịch vụ đang hoạt động.

Các bước triển khai lần đầu trên Sensor:

```bash
sudo apt-get update
sudo apt-get install -y python3.12-venv
sudo python3 -m venv /opt/suricata/s3-venv
sudo /opt/suricata/s3-venv/bin/python -m pip install 'boto3==1.45.7'
sudo /opt/suricata/s3-venv/bin/python -m pip check
```

Lệnh kiểm tra phiên bản và model SDK:

```bash
sudo /opt/suricata/s3-venv/bin/python - <<'PY'
import boto3, botocore
session = boto3.Session(region_name="us-east-1")
s3 = session.client("s3")
members = s3.meta.service_model.operation_model("PutObject").input_shape.members
print("Boto3:", boto3.__version__)
print("Botocore:", botocore.__version__)
print("Credential provider:", session.get_credentials().method)
print("IfNoneMatch supported:", "IfNoneMatch" in members)
print("ChecksumSHA256 supported:", "ChecksumSHA256" in members)
PY
```

| Điều kiện | Kết quả |
| --- | --- |
| Python venv | 3.12.3 |
| Boto3 / Botocore venv | 1.45.7 / 1.45.7 |
| Boto3 hệ thống | Không thay đổi, 1.34.46 |
| pip check | PASS |
| PutObject IfNoneMatch | Có |
| PutObject ChecksumSHA256 | Có |
| IAM provider | iam-role (LabRole) |

Trong quá trình triển khai, Lab hết phiên và cần khởi động lại. Sau khi kết nối lại Sensor, kiểm tra các service, health endpoint, inode của file EVE JSON, file script, venv và quyền truy cập S3 trước khi tiếp tục; không khởi tạo lại dữ liệu hoặc checkpoint chỉ vì một Session Manager mới được mở.

<a id="evidence-38"></a>

![Ảnh 38 – Cài đặt Python virtual environment riêng cho S3.](../../evidence/week-03/s3-log-storage/screenshots/38-sensor-s3-python-venv-installation.png)

*Ảnh 38 – Cài đặt Python virtual environment riêng cho S3.*

<a id="evidence-39"></a>

![Ảnh 39 – Phiên bản SDK production và khả năng conditional write.](../../evidence/week-03/s3-log-storage/screenshots/39-sensor-s3-production-sdk-verification.png)

*Ảnh 39 – Phiên bản SDK production và khả năng conditional write.*

<a id="evidence-39a"></a>

![Ảnh 39a – Kiểm tra Sensor sau khi phiên Lab được khởi động lại.](../../evidence/week-03/s3-log-storage/screenshots/39a-sensor-post-lab-restart-verification.png)

*Ảnh 39a – Kiểm tra Sensor sau khi phiên Lab được khởi động lại.*

### 5.8.4. Kiểm thử uploader trong venv và xác minh readiness

Chạy lại dry-run bộ 74 alert lịch sử bằng Python trong venv:

```bash
sudo /opt/suricata/s3-venv/bin/python /opt/suricata/scripts/upload-alerts-to-s3.py \
  --start 2026-12-17T00:00:00Z \
  --end 2026-12-23T15:20:00Z \
  --expected-count 74 --dry-run
```

Kết quả vẫn là 74 alert, 67.577 bytes gốc, 4.113 bytes nén và cùng các hash như lần Python uploader trước. Việc thay SDK trong venv không thay đổi tập dữ liệu trích xuất hoặc GZIP của fixture đã kiểm tra.

<a id="evidence-40"></a>

![Ảnh 40 – Dry-run uploader bằng Boto3 production trong venv.](../../evidence/week-03/s3-log-storage/screenshots/40-sensor-s3-venv-dry-run-verification.png)

*Ảnh 40 – Dry-run uploader bằng Boto3 production trong venv.*

<a id="evidence-40a"></a>

![Ảnh 40a – Xác minh tổng thể điều kiện sẵn sàng trước khi chạy Scheduler.](../../evidence/week-03/s3-log-storage/screenshots/40a-sensor-production-readiness-verification.png)

*Ảnh 40a – Xác minh tổng thể điều kiện sẵn sàng trước khi chạy Scheduler.*

### 5.8.5. Tạo Checkpoint

#### 5.8.5.1. Cấu trúc trạng thái và quyền truy cập

Checkpoint lưu **thời điểm bắt đầu của cửa sổ tiếp theo**, không phảithời gian upload cuối cùng. Cấu trúc được bảo vệ trong thư mục runtime do root sở hữu. Lần tạo ban đầu dùng thao tác atomic với file tạm, fsync và hard link để tránh ghi đè checkpoint đã có.

```text
/var/lib/suricata-s3-upload/        root:root 700
├── checkpoint.json                root:root 600
├── upload.lock                     khóa thực thi (được Scheduler sử dụng)
└── pending/                        thư mục snapshot hạn chế quyền
```

<a id="evidence-41"></a>

![Ảnh 41 – Tạo thư mục runtime của checkpoint với quyền truy cập hạn chế.](../../evidence/week-03/s3-log-storage/screenshots/41-sensor-s3-checkpoint-directory-creation.png)

*Ảnh 41 – Tạo thư mục runtime của checkpoint với quyền truy cập hạn chế.*

#### 5.8.5.2. Giá trị khởi tạo

Chọn `next_start = 2026-12-23T15:20:00Z` để tiếp tục từ cuối phạm vi lịch sử đã dùng ở manual/test uploader. Đây là mốc có chủ đích: dữ liệu trước mốc đó được lưu ở các prefix kiểm thử, không được coi là đã lưu production.

| Field | Giá trị checkpoint ban đầu |
| --- | --- |
| schema_version | 1 |
| sensor_id | i-0818a0f51591b1f47 |
| source | /var/log/suricata/eve.json |
| next_start | 2026-12-23T15:20:00Z |
| window_seconds | 300 |
| grace_seconds | 120 |
| source_device | 66305 |
| source_inode | 302693 |
| source_size | 52.526.678 bytes (tại thời điểm init) |
| last_success | null |
| initialized_at | 2026-12-23 18:44:42.333626 UTC |

Metadata nguồn hỗ trợ phát hiện việc thay đổi file EVE JSON trong khi checkpoint đang theo dõi. Không dùng checkpoint làm file nhật ký chứa mọi alert.

<a id="evidence-42"></a>

![Ảnh 42 – Khởi tạo checkpoint với cửa sổ đầu tiên xác định.](../../evidence/week-03/s3-log-storage/screenshots/42-sensor-s3-checkpoint-initialization.png)

*Ảnh 42 – Khởi tạo checkpoint với cửa sổ đầu tiên xác định.*

<a id="evidence-43"></a>

![Ảnh 43 – Kiểm tra JSON checkpoint, owner/mode và trạng thái trước xử lý.](../../evidence/week-03/s3-log-storage/screenshots/43-sensor-s3-checkpoint-state-verification.png)

*Ảnh 43 – Kiểm tra JSON checkpoint, owner/mode và trạng thái trước xử lý.*

### 5.8.6. Xây dựng và triển khai Scheduler Python

Source code: [scheduled-s3-upload.py](../../scripts/scheduled-s3-upload.py).

#### 5.8.6.1. Preflight và các điều kiện xử lý

Trước khi xử lý production, kiểm tra checkpoint, file nguồn, script uploader, hash uploader, virtual environment, quyền truy cập và thông tin Sensor. Preflight đạt 9/9 điều kiện trong lần thử.

Chức năng chính:

| Thành phần | Trách nhiệm |
| --- | --- |
| `run_scheduler(max_windows, execute)` | Lấy lock non-blocking, tính kế hoạch, thực thi từng window đã đủ điều kiện |
| `load_checkpoint` | Đọc schema và cấu hình checkpoint |
| `create_window_snapshot(state, start, end)` | Tạo snapshot JSONL cố định hoặc dùng lại snapshot đang pending |
| `execute_uploader` | Gọi Python uploader bằng subprocess với snapshot, timestamp và production mode |
| `process_window` | Kiểm tra nguồn, upload, cập nhật checkpoint khi thành công và dọn snapshot |
| `save_checkpoint` | Ghi file tạm, fsync, atomic replace và fsync thư mục |

Snapshot có tên `alerts-<start>-<end>.jsonl` và được tạo trong thư mục pending. Script đọc trong giới hạn kích thước file nguồn, kiểm tra bản ghi đầy đủ và chỉ lấy alert nằm trong window. Khi thấy snapshot đã tồn tại của window đang retry, không trích xuất lại từ nguồn đang thay đổi.

<a id="evidence-44"></a>

![Ảnh 44 – Kết quả kiểm tra preflight của Scheduler trước production.](../../evidence/week-03/s3-log-storage/screenshots/44-sensor-s3-scheduler-preflight-verification.png)

*Ảnh 44 – Kết quả kiểm tra preflight của Scheduler trước production.*

#### 5.8.6.2. Công thức xác định cửa sổ

Giả sử now là epoch UTC, window = 300 giây, grace = 120 giây:

```text
eligible_end = floor((now - grace) / window) * window
pending_windows = max(0, floor((eligible_end - next_start) / window))
planned_windows = min(pending_windows, max_windows)
```

Ví dụ lúc 18:51:49 UTC ngày 23/12/2026, `eligible_end` = 18:45:00 UTC. Với checkpoint 15:20:00 UTC, còn 41 cửa sổ tương ứng 205 phút dữ liệu. Nếu giới hạn batch là 12 thì chỉ xử lý tối đa 12 cửa sổ trong lần chạy này.

Window bắt đầu từ checkpoint, kết thúc sau 300 giây. Tham số grace cho phép chờ thêm trước khi thu thập window để giảm rủi ro alert tới muộn. Đây không phải cơ chế bảo đảm mọi alert đến chậm tùy ý đều được lưu.

<a id="evidence-45"></a>

![Ảnh 45 – Kiểm tra phép tính eligible end, backlog và batch.](../../evidence/week-03/s3-log-storage/screenshots/45-sensor-s3-time-window-calculation.png)

*Ảnh 45 – Kiểm tra phép tính eligible end, backlog và batch.*

#### 5.8.6.3. Kiểm tra code trên Windows và unit tests

```powershell
python -m py_compile .\scripts\scheduled-s3-upload.py
Get-Item .\scripts\scheduled-s3-upload.py
Get-FileHash .\scripts\scheduled-s3-upload.py -Algorithm SHA256
```

Script có dung lượng 16.884 bytes, SHA-256 như mục 3.2. Các bài unit test về thời gian trong lần thực hiện đạt 8/8 PASS, gồm trường hợp bình thường, ngay trước boundary, đúng boundary, qua nửa đêm, sang ngày mới, backlog 41 window, không có backlog và chênh lệch âm (clamp về 0).

<a id="evidence-46"></a>

![Ảnh 46 – Kiểm tra cú pháp, dung lượng và SHA-256 Scheduler trên Windows.](../../evidence/week-03/s3-log-storage/screenshots/46-windows-s3-scheduler-script-validation.png)

*Ảnh 46 – Kiểm tra cú pháp, dung lượng và SHA-256 Scheduler trên Windows.*

<a id="evidence-47"></a>

![Ảnh 47 – Tám trường hợp unit test về tính cửa sổ thời gian.](../../evidence/week-03/s3-log-storage/screenshots/47-windows-s3-scheduler-time-window-unit-tests.png)

*Ảnh 47 – Tám trường hợp unit test về tính cửa sổ thời gian.*

#### 5.8.6.4. Trung chuyển script và cài trên Sensor

Script được upload từ Windows vào `suricata/tests/script-deploy/<full-scheduler-sha256>/scheduled-s3-upload.py`. Lần đầu có lỗi AccessDenied với explicit deny của phiên credentials Lab đã hết hạn. Làm mới Cloud Access credentials của Lab, kiểm tra identity rồi thực hiện lại bằng phiên hợp lệ; không thay IAM policy để vượt qua explicit deny.

Object staging Scheduler:

- Size: 16.884 bytes.
- Encryption: AES256.
- Version ID: `hChbZaLF5HYIx8iQdfTwe7gidJld3Ywy`.
- Upload: 2026-12-23 19:01:13 UTC.

Sau khi tải file từ S3 xuống Sensor, 5 điều kiện xác minh file staging đạt PASS trước khi cài đặt. File tại `/opt/suricata/scripts/scheduled-s3-upload.py` được xác nhận root:root, mode 755 và hash khớp Windows.

```bash
sudo stat -c '%U:%G %a %s %n' /opt/suricata/scripts/scheduled-s3-upload.py
sudo sha256sum /opt/suricata/scripts/scheduled-s3-upload.py
sudo /opt/suricata/s3-venv/bin/python -m py_compile /opt/suricata/scripts/scheduled-s3-upload.py
sudo /opt/suricata/s3-venv/bin/python /opt/suricata/scripts/scheduled-s3-upload.py --help
```

<a id="evidence-48"></a>

![Ảnh 48 – Upload file Scheduler vào prefix staging và xác minh metadata.](../../evidence/week-03/s3-log-storage/screenshots/48-windows-s3-scheduler-deployment-upload.png)

*Ảnh 48 – Upload file Scheduler vào prefix staging và xác minh metadata.*

<a id="evidence-49"></a>

![Ảnh 49 – Tải file staging xuống Sensor, kiểm tra các điều kiện toàn vẹn.](../../evidence/week-03/s3-log-storage/screenshots/49-sensor-s3-scheduler-transfer-verification.png)

*Ảnh 49 – Tải file staging xuống Sensor, kiểm tra các điều kiện toàn vẹn.*

<a id="evidence-50"></a>

![Ảnh 50 – Cài đặt Scheduler và kiểm tra source code trên Sensor.](../../evidence/week-03/s3-log-storage/screenshots/50-sensor-s3-scheduler-installation-verification.png)

*Ảnh 50 – Cài đặt Scheduler và kiểm tra source code trên Sensor.*

#### 5.8.6.5. Dry-run Scheduler

Tham số:

- `--dry-run`: lập kế hoạch, không invoke uploader, không gửi S3, không cập nhật checkpoint (chế độ mặc định).
- `--execute`: chạy production thực tế.
- `--max-windows N`: giới hạn số cửa sổ 1–12.

Các lệnh dry-run chỉ đọc trạng thái, có thể dùng để quan sát backlog:

```bash
sudo /opt/suricata/s3-venv/bin/python /opt/suricata/scripts/scheduled-s3-upload.py --dry-run --max-windows 1
sudo /opt/suricata/s3-venv/bin/python /opt/suricata/scripts/scheduled-s3-upload.py --dry-run --max-windows 12
```

| Trường hợp | Single window | Batch |
| --- | --- | --- |
| Thời điểm kiểm thử UTC | 19:06:41 | 19:07:11 |
| Eligible end | 19:00 | 19:05 |
| Pending windows | 44 | 45 |
| Planned windows | 1 | 12 |
| Cửa sổ dự kiến từ checkpoint | 15:20–15:25 | 15:20–16:20 |
| Thay đổi checkpoint | Không | Không |
| Upload S3 production | Không | Không |

Checkpoint SHA-256 trước và sau hai dry-run:

```text
fb2a4025b9fb36269b60efb9269d7357755ff737bc1f4b0c390854970389cf6b
```

Danh sách production trước và sau vẫn 0 object. Dry-run Scheduler chỉ in kế hoạch, khác với dry-run uploader (thực hiện trích xuất/nén nhưng không upload).

<a id="evidence-51"></a>

![Ảnh 51 – Dry-run Scheduler với một window.](../../evidence/week-03/s3-log-storage/screenshots/51-sensor-s3-scheduler-single-window-dry-run.png)

*Ảnh 51 – Dry-run Scheduler với một window.*

<a id="evidence-52"></a>

![Ảnh 52 – Dry-run Scheduler với batch tối đa 12 window.](../../evidence/week-03/s3-log-storage/screenshots/52-sensor-s3-scheduler-batch-dry-run.png)

*Ảnh 52 – Dry-run Scheduler với batch tối đa 12 window.*

<a id="evidence-53"></a>

![Ảnh 53 – Đối chiếu checkpoint và số object trước/sau dry-run.](../../evidence/week-03/s3-log-storage/screenshots/53-sensor-s3-scheduler-dry-run-integrity-verification.png)

*Ảnh 53 – Đối chiếu checkpoint và số object trước/sau dry-run.*

#### 5.8.6.6. Kiểm thử production từng window và batch

Trước khi bật Timer, kiểm tra dữ liệu trong 13 cửa sổ liên tục từ 15:20 đến 16:25 UTC ngày 23/12/2026. Baseline: 12 window đầu không có alert, window thứ 13 (16:20–16:25) có 3 alert SID 2100498.

<a id="evidence-54"></a>

![Ảnh 54 – Baseline số alert của 13 window trước khi chạy production.](../../evidence/week-03/s3-log-storage/screenshots/54-sensor-s3-production-baseline-statistics.png)

*Ảnh 54 – Baseline số alert của 13 window trước khi chạy production.*

Lần thử production có chủ đích (lệnh lịch sử; không chạy lại trên hệ thống đang dùng Timer):

```bash
sudo /opt/suricata/s3-venv/bin/python /opt/suricata/scripts/scheduled-s3-upload.py --execute --max-windows 1
```

Xử lý 15:20–15:25, snapshot được tạo, uploader báo không có alert, không tạo object rỗng, checkpoint tiến đến 15:25 và snapshot được dọn. Exit code 0.

<a id="evidence-55"></a>

![Ảnh 55 – Chạy single window thực tế, không tạo object khi không có alert.](../../evidence/week-03/s3-log-storage/screenshots/55-sensor-s3-single-window-production-execution.png)

*Ảnh 55 – Chạy single window thực tế, không tạo object khi không có alert.*

<a id="evidence-56"></a>

![Ảnh 56 – Checkpoint tiến đến cửa sổ tiếp theo sau single window.](../../evidence/week-03/s3-log-storage/screenshots/56-sensor-s3-checkpoint-advancement-verification.png)

*Ảnh 56 – Checkpoint tiến đến cửa sổ tiếp theo sau single window.*

Tiếp tục batch tối đa 12:

```bash
sudo /opt/suricata/s3-venv/bin/python /opt/suricata/scripts/scheduled-s3-upload.py --execute --max-windows 12
```

Batch xử lý 15:25–16:25, gồm 11 window rỗng và 1 window có 3 alert. Cửa sổ có alert được nén và upload vào production. Sau batch:

- Completed windows: 12.
- Next checkpoint: 2026-12-23T16:25:00Z.
- Last success: 16:20–16:25.
- Completed at: 2026-12-23 19:13:40.357864 UTC.
- Source device/inode không đổi; source_size cập nhật 54.484.398 bytes.
- Checkpoint root:root 600, pending trống.

<a id="evidence-57"></a>

![Ảnh 57 – Production batch xử lý 12 window, gồm một window có alert.](../../evidence/week-03/s3-log-storage/screenshots/57-sensor-s3-batch-production-execution.png)

*Ảnh 57 – Production batch xử lý 12 window, gồm một window có alert.*

#### 5.8.6.7. Kiểm tra production object đầu tiên

```text
suricata/alerts/sensor=i-0818a0f51591b1f47/year=2026/month=12/day=23/
alerts-20261223T162000Z-20261223T162500Z-ba43445d1c61f04931e81327f5d57c40f939106049e93a93f56e625d059e0d06.jsonl.gz
```

| Chỉ số | Giá trị |
| --- | --- |
| Original size | 2.813 bytes |
| Compressed size | 611 bytes |
| Saved size | 2.202 bytes |
| Size reduction | 78,28% |
| Compression ratio | 4,60:1 |
| Total alerts / SID 2100498 | 3 / 3 |
| Version ID | `1.1.I0DOyKQESfRtWyT8.GrAodR7oi1m` |
| ETag | `e1850ea5d7473c0eb46828d095aa919b` |
| Last modified | 2026-12-23 19:13:41 UTC |
| Encryption | AES256 |
| Original SHA-256 | `b3f8ab53bfe83b1eb35a3a515365defd6f6dcba0010ca3426f0b2ec30f79eee9` |
| Compressed SHA-256 | `ba43445d1c61f04931e81327f5d57c40f939106049e93a93f56e625d059e0d06` |

Production prefix tại thời điểm này có đúng 1 object. Flow ID của ba cảnh báo (từng xuất hiện trong CloudWatch test trước đó):

| Timestamp UTC ngày 23/12/2026 | Flow ID |
| --- | --- |
| 16:20:09.299545 | 440031992968096 |
| 16:20:11.307109 | 1035050856206670 |
| 16:20:13.314725 | 1631212399555847 |

Đối chiếu 13 điều kiện đã kiểm tra: HTTP status, SSE-S3, Version ID, compressed size, số alert, metadata count, event type, thống kê signature, time window, SHA-256 metadata, S3 checksum, local/S3 byte equality, CloudWatch E2E flow IDs đều PASS.

<a id="evidence-58"></a>

![Ảnh 58 – Xác minh số production object, Object Key và kích thước.](../../evidence/week-03/s3-log-storage/screenshots/58-sensor-s3-production-object-verification.png)

*Ảnh 58 – Xác minh số production object, Object Key và kích thước.*

<a id="evidence-59"></a>

![Ảnh 59 – Kiểm tra toàn vẹn object đầu tiên, thống kê 3 alert và Flow ID.](../../evidence/week-03/s3-log-storage/screenshots/59-sensor-s3-production-data-integrity-verification.png)

*Ảnh 59 – Kiểm tra toàn vẹn object đầu tiên, thống kê 3 alert và Flow ID.*

<a id="evidence-60"></a>

![Ảnh 60 – Trạng thái checkpoint và pending directory sau batch production.](../../evidence/week-03/s3-log-storage/screenshots/60-sensor-s3-batch-checkpoint-verification.png)

*Ảnh 60 – Trạng thái checkpoint và pending directory sau batch production.*

#### 5.8.6.8. Kiểm thử Failure Recovery, Retry và Idempotency

**a. Giả lập lỗi và retry**

Mục tiêu là xác minh một lần gọi uploader thất bại không làm Scheduler bỏ qua window. Sử dụng checkpoint và pending directory tạm cho bài kiểm thử, không reset checkpoint production. Window test 16:20–16:25 đã có object production được xác minh ở mục trước, cho phép kiểm tra retry trùng nội dung.

- Test 1: tạo snapshot chứa 3 alert, giả lập lỗi uploader. Checkpoint test giữ nguyên 16:20; snapshot vẫn tồn tại. Hash snapshot là `b3f8ab53bfe83b1eb35a3a515365defd6f6dcba0010ca3426f0b2ec30f79eee9`.
- Test 2: retry cùng window, tái sử dụng snapshot, hash khớp. Uploader tìm thấy object đã có và xác minh thuộc tính, báo SKIP. Checkpoint test tiến đến 16:25; snapshot test được dọn.
- Sau cùng đối chiếu production checkpoint, Version ID, ETag, checksum và số phiên bản; tất cả không đổi. Before versions = 1, After versions = 1.

SHA-256 checkpoint production trước test:

```text
f8087144f4074a9689569207bb0bdac77589563d024e49269e04e112e701e291
```

Bài kiểm thử không ghi đè log production và không tiến checkpoint production. Đây là kiểm thử retry và giữ nguyên snapshot trong tình huống lỗi giả lập, không phải phép thử mất mạng kéo dài hoặc crash thực tế tại mọi điểm.

<a id="evidence-61"></a>

![Ảnh 61 – Test lỗi uploader: checkpoint được giữ nguyên, snapshot còn lại để retry.](../../evidence/week-03/s3-log-storage/screenshots/61-sensor-s3-scheduler-failure-recovery-test.png)

*Ảnh 61 – Test lỗi uploader: checkpoint được giữ nguyên, snapshot còn lại để retry.*

<a id="evidence-62"></a>

![Ảnh 62 – Retry tái sử dụng snapshot; SKIP object đã tồn tại, Version ID và production checkpoint không đổi.](../../evidence/week-03/s3-log-storage/screenshots/62-sensor-s3-scheduler-idempotency-verification.png)

*Ảnh 62 – Retry tái sử dụng snapshot; SKIP object đã tồn tại, Version ID và production checkpoint không đổi.*

**b. File locking – ngăn chạy song song**

Scheduler dùng khóa file non-blocking (fcntl) trên `upload.lock`. Bài test cho process đầu tiên giữ lock thật; process Scheduler thứ hai được gọi với biện pháp test ngăn xử lý production ngoài ý muốn, thoát 0 và báo `SKIP: Another scheduler instance is running`. Sau khi process đầu giải phóng khóa, có thể lấy lock lại. Production checkpoint và pending snapshots không thay đổi.

File lock bảo vệ nhiều process sử dụng cùng state directory trên Sensor; không phải distributed lock giữa nhiều Sensor.

<a id="evidence-63"></a>

![Ảnh 63 – Kiểm thử process thứ hai bị SKIP và lock có thể lấy lại sau khi giải phóng.](../../evidence/week-03/s3-log-storage/screenshots/63-sensor-s3-scheduler-file-locking-test.png)

*Ảnh 63 – Kiểm thử process thứ hai bị SKIP và lock có thể lấy lại sau khi giải phóng.*

**c. Conditional Write – ngăn ghi đè object trên S3**

Kiểm thử trực tiếp conditional PutObject trong prefix:

```text
suricata/tests/conditional-write/conditional-write-426ce9eb359f4a2fbfc03e95ef75c74f.txt
```

Lần ghi đầu sử dụng IfNoneMatch="*" thành công HTTP 200. Lần ghi thứ hai vào cùng key với nội dung khác bị từ chối HTTP 412 PreconditionFailed. Dữ liệu gốc 44 bytes còn nguyên sau download; Version ID, checksum, ETag và kích thước không đổi; chỉ tồn tại 1 phiên bản, không có delete marker. Production checkpoint không thay đổi. Tất cả 12/12 validation PASS.

<a id="evidence-64"></a>

![Ảnh 64 – S3 conditional write: lần ghi đầu HTTP 200, duplicate bị HTTP 412, giữ nguyên object.](../../evidence/week-03/s3-log-storage/screenshots/64-sensor-s3-conditional-write-verification.png)

*Ảnh 64 – S3 conditional write: lần ghi đầu HTTP 200, duplicate bị HTTP 412, giữ nguyên object.*

Kết quả kiểm thử kết hợp: cùng snapshot tạo cùng key, kiểm tra trước khi ghi, conditional write bảo vệ trường hợp key đã tồn tại tại thời điểm PutObject, file lock giảm cạnh tranh giữa các lần chạy local, checkpoint chỉ tiến sau khi uploader thành công. Không tuyên bố hệ thống cung cấp exactly-once tuyệt đối trong mọi tình huống phân tán.

### 5.8.7. Systemd Service

#### 5.8.7.1. Cấu hình service unit

File repository: [suricata-s3-upload.service](../../sensor/systemd/suricata-s3-upload.service).

```ini
[Unit]
Description=Suricata S3 Alert Upload Scheduler
Wants=network-online.target
After=network-online.target suricata.service

[Service]
Type=oneshot
User=root
Group=root

WorkingDirectory=/opt/suricata/scripts

ExecStart=/opt/suricata/s3-venv/bin/python /opt/suricata/scripts/scheduled-s3-upload.py --execute --max-windows 12

TimeoutStartSec=45min
RemainAfterExit=no
Restart=no

Environment=PYTHONUNBUFFERED=1
Environment=PYTHONDONTWRITEBYTECODE=1

StandardOutput=journal
StandardError=journal
SyslogIdentifier=suricata-s3-upload

UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/var/lib/suricata-s3-upload
```

| Cấu hình | Mục đích |
| --- | --- |
| Type=oneshot | Thực hiện một batch rồi kết thúc, không chạy daemon liên tục |
| ExecStart | Dùng Python venv và Scheduler production, giới hạn 12 windows |
| TimeoutStartSec=45min | Hạn chế thời gian chờ của cả lần thực thi service |
| RemainAfterExit=no, Restart=no | Service về inactive sau hoàn thành, không dùng vòng lặp auto-restart |
| ProtectSystem=strict, ReadWritePaths | Giới hạn khả năng ghi của service vào vùng runtime được chỉ định |
| UMask=0077 | Hạn chế quyền mặc định của file mới tạo |
| NoNewPrivileges, PrivateTmp | Bổ sung cơ chế hardening |
| StandardOutput/StandardError=journal | Thu thập log để theo dõi bằng journalctl |

Service unit không có [Install], do Timer sẽ kích hoạt service. Không cần enable service trực tiếp. `After=suricata.service` là quan hệ ordering, không tự nó bảo đảm Suricata đã hoàn tất khởi tạo hay log luôn sẵn sàng; vẫn phải kiểm tra thực tế.

#### 5.8.7.2. Cài đặt, kiểm tra hash và syntax

Trên Windows file từng có 674 bytes do CRLF, sau chuyển LF còn 645 bytes nhưng thiếu byte xuống dòng cuối file; đã chỉnh thành 646 bytes và hash khớp với EC2. Không chỉ so sánh nội dung bằng mắt.

```powershell
Get-Item .\sensor\systemd\suricata-s3-upload.service
Get-FileHash .\sensor\systemd\suricata-s3-upload.service -Algorithm SHA256
```

<a id="evidence-65"></a>

![Ảnh 65 – Kiểm tra file service trên Windows với kích thước 646 bytes và SHA-256 cuối cùng.](../../evidence/week-03/s3-log-storage/screenshots/65-windows-s3-systemd-service-configuration.png)

*Ảnh 65 – Kiểm tra file service trên Windows với kích thước 646 bytes và SHA-256 cuối cùng.*

Trên Sensor, file được đặt tại `/etc/systemd/system/suricata-s3-upload.service`, root:root, mode 644. Kiểm tra:

```bash
sudo stat -c 'Owner: %U | Group: %G | Mode: %a | Size: %s bytes' /etc/systemd/system/suricata-s3-upload.service
sudo sha256sum /etc/systemd/system/suricata-s3-upload.service
sudo systemd-analyze verify /etc/systemd/system/suricata-s3-upload.service; echo "Syntax verification exit code: $?"
sudo systemctl daemon-reload; echo "Daemon reload exit code: $?"
systemctl show suricata-s3-upload.service --no-pager -p LoadState -p ActiveState -p SubState -p UnitFileState -p Type -p User -p Group -p TimeoutStartUSec -p ProtectSystem -p ReadWritePaths -p ExecStart
```

Syntax verification exit code 0. Công cụ phát cảnh báo riêng của `suricata-health.service:8` về việc dùng special user nobody; không phải lỗi cú pháp của S3 Service và không bỏ qua khi đánh giá hardening dài hạn. Ảnh thuộc tính Service xác nhận LoadState=loaded, Type=oneshot, User/Group=root, ProtectSystem=strict, ReadWritePaths chính xác, UnitFileState=static và trạng thái trước thực thi inactive/dead.

<a id="evidence-66"></a>

![Ảnh 66 – Service được cài đặt trên EC2, root:root, mode 644 và hash khớp.](../../evidence/week-03/s3-log-storage/screenshots/66-sensor-s3-systemd-service-installation.png)

*Ảnh 66 – Service được cài đặt trên EC2, root:root, mode 644 và hash khớp.*

<a id="evidence-67"></a>

![Ảnh 67 – Kiểm tra cú pháp, daemon reload và thuộc tính Systemd Service.](../../evidence/week-03/s3-log-storage/screenshots/67-sensor-s3-systemd-service-validation.png)

*Ảnh 67 – Kiểm tra cú pháp, daemon reload và thuộc tính Systemd Service.*

#### 5.8.7.3. Dry-run trước lần thực thi service đầu tiên

Sau một lần Lab khởi động lại khoảng 23:10 UTC ngày 23/12/2026, xác minh các dịch vụ active, health HTTP 200, inode nguồn vẫn 302693 và checkpoint được giữ từ 16:25. Dry-run lúc 23:20:02 cho thấy còn 82 pending windows, eligible end 23:15, kế hoạch xử lý 12 windows từ 16:25 đến 17:25. Không đổi checkpoint, không upload.

<a id="evidence-68"></a>

![Ảnh 68 – Dry-run trước lần chạy Systemd Service đầu tiên, 82 pending và 12 planned windows.](../../evidence/week-03/s3-log-storage/screenshots/68-sensor-s3-systemd-service-pre-execution.png)

*Ảnh 68 – Dry-run trước lần chạy Systemd Service đầu tiên, 82 pending và 12 planned windows.*

#### 5.8.7.4. Chạy service lần đầu và xem journal

Đây là lần thử thủ công trước khi Timer được cài/enabled:

```bash
RUN_START=$(date -u '+%Y-%m-%d %H:%M:%S UTC')
sudo systemctl start suricata-s3-upload.service; echo "Service start exit code: $?"
sudo systemctl show suricata-s3-upload.service --no-pager -p Result -p ActiveState -p SubState -p ExecMainCode -p ExecMainStatus -p ExecMainStartTimestamp -p ExecMainExitTimestamp
sudo journalctl -u suricata-s3-upload.service --since "$RUN_START" --no-pager
```

Kết quả Service start exit code 0, Result=success, inactive/dead sau khi hoàn thành; một số thuộc tính ExecMain timestamp trống trong lần show nên dùng journal làm bằng chứng thực thi. Journal xác nhận hoàn tất lúc 23:20:58.165829, 12 window đều rỗng, 16,600 giây CPU, checkpoint tiến đến 17:25. Không tạo thêm object production vì tất cả window không có alert.

<a id="evidence-69"></a>

![Ảnh 69 – Kết quả lần thực thi Systemd Service đầu tiên.](../../evidence/week-03/s3-log-storage/screenshots/69-sensor-s3-systemd-service-execution.png)

*Ảnh 69 – Kết quả lần thực thi Systemd Service đầu tiên.*

<a id="evidence-70"></a>

![Ảnh 70 – Journal cho thấy upload xử lý cửa sổ rỗng, checkpoint cập nhật, service hoàn thành.](../../evidence/week-03/s3-log-storage/screenshots/70-sensor-s3-systemd-service-journal.png)

*Ảnh 70 – Journal cho thấy upload xử lý cửa sổ rỗng, checkpoint cập nhật, service hoàn thành.*

<a id="evidence-71"></a>

![Ảnh 71 – Checkpoint sau 12 window và pending directory đã được dọn.](../../evidence/week-03/s3-log-storage/screenshots/71-sensor-s3-systemd-service-checkpoint-verification.png)

*Ảnh 71 – Checkpoint sau 12 window và pending directory đã được dọn.*

<a id="evidence-72"></a>

![Ảnh 72 – Production prefix vẫn có 1 object 611 bytes sau khi xử lý các window rỗng.](../../evidence/week-03/s3-log-storage/screenshots/72-sensor-s3-systemd-service-production-objects.png)

*Ảnh 72 – Production prefix vẫn có 1 object 611 bytes sau khi xử lý các window rỗng.*

### 5.8.8. Systemd Timer

#### 5.8.8.1. Thiết kế lịch chạy

Mỗi 5 phút theo UTC tại phút 00, 05, 10, ...; sử dụng lịch tuyệt đối và Persistent=true để có thể kích hoạt sau thời gian hệ thống không hoạt động nếu đã bỏ lỡ lịch. Persistent không khởi chạy lại riêng từng tick đã bỏ lỡ; phần bắt kịp dữ liệu được thực hiện bằng checkpoint và backlog window của Scheduler.

Kiểm tra calendar trước khi tạo Timer:

```bash
date -u
systemd-analyze calendar --iterations=6 '*-*-* *:00/5:00 UTC'
```

Lần kiểm tra lúc 23:26 UTC cho các mốc tiếp theo 23:30, 23:35, 23:40, 23:45, 23:50, 23:55 UTC ngày 23/12/2026.

<a id="evidence-73"></a>

![Ảnh 73 – Kiểm tra biểu thức calendar của Timer với 6 lần kích hoạt liên tiếp.](../../evidence/week-03/s3-log-storage/screenshots/73-sensor-s3-systemd-timer-calendar-verification.png)

*Ảnh 73 – Kiểm tra biểu thức calendar của Timer với 6 lần kích hoạt liên tiếp.*

#### 5.8.8.2. File cấu hình Timer

File repository: [suricata-s3-upload.timer](../../sensor/systemd/suricata-s3-upload.timer).

```ini
[Unit]
Description=Run Suricata S3 Alert Upload Every 5 Minutes

[Timer]
OnCalendar=*-*-* *:00/5:00 UTC
AccuracySec=1s
RandomizedDelaySec=0
Persistent=true
Unit=suricata-s3-upload.service

[Install]
WantedBy=timers.target
```

| Thuộc tính | Ý nghĩa |
| --- | --- |
| OnCalendar | Lịch 5 phút UTC |
| AccuracySec | Độ chính xác lịch yêu cầu 1 giây, không cam kết thời gian thực cứng |
| RandomizedDelaySec | Không thêm khoảng delay ngẫu nhiên |
| Persistent | Bổ sung khả năng kích hoạt khi bỏ lỡ calendar |
| Unit | Service được kích hoạt |
| WantedBy | Cho phép enable timer tại timers.target |

Cài file `/etc/systemd/system/suricata-s3-upload.timer`, owner root:root, mode 644, size 222 bytes. Kiểm tra SHA-256 và syntax:

```bash
sudo cat /etc/systemd/system/suricata-s3-upload.timer
sudo stat -c '%U:%G %a %s %n' /etc/systemd/system/suricata-s3-upload.timer
sudo sha256sum /etc/systemd/system/suricata-s3-upload.timer
sudo systemd-analyze verify /etc/systemd/system/suricata-s3-upload.timer; echo "Timer syntax verification exit code: $?"
sudo systemctl daemon-reload; echo "Daemon reload exit code: $?"
systemctl show suricata-s3-upload.timer --no-pager -p LoadState -p ActiveState -p SubState -p UnitFileState -p TimersCalendar -p Persistent -p AccuracyUSec
```

Syntax 0, daemon reload 0. Timer trước activation ở trạng thái loaded, inactive/dead, disabled, Persistent=yes. Windows lưu file LF, UTF-8 không BOM, size và SHA-256 khớp EC2.

<a id="evidence-74"></a>

![Ảnh 74 – Timer unit được tạo và cài vào /etc/systemd/system với owner/mode/hash phù hợp.](../../evidence/week-03/s3-log-storage/screenshots/74-sensor-s3-systemd-timer-installation.png)

*Ảnh 74 – Timer unit được tạo và cài vào /etc/systemd/system với owner/mode/hash phù hợp.*

<a id="evidence-75"></a>

![Ảnh 75 – Timer syntax exit code 0, daemon reload exit code 0 và thuộc tính Timer.](../../evidence/week-03/s3-log-storage/screenshots/75-sensor-s3-systemd-timer-validation.png)

*Ảnh 75 – Timer syntax exit code 0, daemon reload exit code 0 và thuộc tính Timer.*

<a id="evidence-76"></a>

![Ảnh 76 – File Timer trong repository Windows, 222 bytes và SHA-256 trùng EC2.](../../evidence/week-03/s3-log-storage/screenshots/76-windows-s3-systemd-timer-configuration.png)

*Ảnh 76 – File Timer trong repository Windows, 222 bytes và SHA-256 trùng EC2.*

#### 5.8.8.3. Enable và kích hoạt Timer

Lần kích hoạt thực tế ngày 23/12/2026:

```bash
TIMER_TEST_START=$(date -u '+%Y-%m-%d %H:%M:%S UTC')
sudo systemctl enable --now suricata-s3-upload.timer; echo "Timer activation exit code: $?"
systemctl is-enabled suricata-s3-upload.timer
systemctl is-active suricata-s3-upload.timer
systemctl status suricata-s3-upload.timer --no-pager -l
systemctl list-timers --all suricata-s3-upload.timer --no-pager
```

Timer enable thành công (symlink dưới timers.target.wants), active(waiting) từ 23:36:12, next trigger là 23:40:00 UTC. Khi kiểm tra journal trước 23:40 thấy No entries, đúng vì chưa đến chu kỳ. Không chạy service thủ công trong bài kiểm thử Timer.

<a id="evidence-77"></a>

![Ảnh 77 – Enable và start Timer, kích hoạt lịch tự động.](../../evidence/week-03/s3-log-storage/screenshots/77-sensor-s3-systemd-timer-activation.png)

*Ảnh 77 – Enable và start Timer, kích hoạt lịch tự động.*

<a id="evidence-78"></a>

![Ảnh 78 – Xác minh next trigger, last trigger và trạng thái lịch của Timer.](../../evidence/week-03/s3-log-storage/screenshots/78-sensor-s3-systemd-timer-schedule-verification.png)

*Ảnh 78 – Xác minh next trigger, last trigger và trạng thái lịch của Timer.*

### 5.8.9. Automatic Execution và Backlog Recovery

#### 5.8.9.1. Thực thi tự động nhiều chu kỳ

Lần Timer tự kích hoạt đầu tiên: 23:40:00–23:40:18 UTC, xử lý 12 window, checkpoint tiến từ 17:25 đến 18:25. Lần thứ hai: 23:45:00–23:45:19 UTC, xử lý 12 window, checkpoint đến 19:25. Journal cho thấy mỗi lần Systemd tự start, Scheduler hoàn thành, sau đó Service deactivated successfully và finished.

| Thời điểm trigger UTC | Window xử lý | Checkpoint sau chạy | Kết quả |
| --- | ---: | --- | --- |
| 23:40:00 | 12 | 18:25 | PASS |
| 23:45:00 | 12 | 19:25 | PASS |
| 23:50:00 | 12 | 20:25 | PASS (checkpoint lúc 23:50:18) |

Lệnh lấy journal tách riêng lần đầu và tóm tắt các lần tự động:

```bash
sudo journalctl -u suricata-s3-upload.service --since "2026-12-23 23:40:00 UTC" --until "2026-12-23 23:44:59 UTC" --no-pager -n 40
sudo journalctl -u suricata-s3-upload.service --since "2026-12-23 23:36:02 UTC" --no-pager | grep -E 'Starting |Finished |Completed windows:|Next checkpoint:|PASS: Scheduler execution completed'
```

<a id="evidence-79"></a>

![Ảnh 79 – Journal lần Timer đầu tiên tự kích hoạt service lúc 23:40 UTC.](../../evidence/week-03/s3-log-storage/screenshots/79-sensor-s3-timer-first-automatic-execution.png)

*Ảnh 79 – Journal lần Timer đầu tiên tự kích hoạt service lúc 23:40 UTC.*

<a id="evidence-80"></a>

![Ảnh 80 – Checkpoint sau các lần thực thi tự động và pending directory trống.](../../evidence/week-03/s3-log-storage/screenshots/80-sensor-s3-timer-automatic-checkpoint-verification.png)

*Ảnh 80 – Checkpoint sau các lần thực thi tự động và pending directory trống.*

<a id="evidence-81"></a>

![Ảnh 81 – Đối chiếu hai lần Timer thực thi liên tiếp lúc 23:40 và 23:45.](../../evidence/week-03/s3-log-storage/screenshots/81-sensor-s3-timer-multiple-automatic-executions.png)

*Ảnh 81 – Đối chiếu hai lần Timer thực thi liên tiếp lúc 23:40 và 23:45.*

#### 5.8.9.2. Kiểm tra backlog

Lúc 23:48:14 UTC, checkpoint 19:25, eligible_end 23:45, pending 52 window (260 phút). Scheduler đang bắt kịp backlog. Không reset checkpoint để làm cho pending về 0 vì sẽ bỏ các cửa sổ chưa xử lý.

Sau khi tiếp tục để Timer chạy, quan sát lúc 00:11:54 UTC ngày 24/12/2026:

| Field | Kết quả |
| --- | --- |
| Checkpoint | 2026-12-24T00:05:00Z |
| Eligible end | 2026-12-24T00:05:00Z |
| Pending windows | 0 |
| Pending minutes | 0 |
| Trạng thái | PASS: All eligible windows processed / Scheduler caught up |

Đây là trạng thái đã xử lý hết window đủ điều kiện tại thời điểm đo, không có nghĩa pending sẽ luôn bằng 0. Khi thời gian tiến qua ranh giới grace, một window mới sẽ đủ điều kiện và được xử lý ở kỳ sau. Ảnh 82 là minh chứng kiểm tra backlog; kết quả zero pending được ghi nhận trong terminal sau khi chờ các chu kỳ (cần giữ ảnh đúng thời điểm nếu đã chụp thay thế).

<a id="evidence-82"></a>

![Ảnh 82 – Kiểm tra trạng thái phục hồi backlog của Scheduler.](../../evidence/week-03/s3-log-storage/screenshots/82-sensor-s3-timer-backlog-recovery-verification.png)

*Ảnh 82 – Kiểm tra trạng thái phục hồi backlog của Scheduler.*

### 5.8.10. Kiểm thử phục hồi sau reboot

#### 5.8.10.1. Pre-reboot

Dừng Timer tạm thời bằng systemctl stop (không disable), xác minh không còn batch đang chạy trước reboot và lưu trạng thái để đối chiếu. Không sửa checkpoint. Tại 00:13:28 UTC ngày 24/12/2026:

- Boot ID: `89243391-249b-481c-955d-31b3c8cb6f31`.
- Uptime: khoảng 1 giờ 03 phút.
- Suricata, Health và CloudWatch Agent đều active.
- Timer vẫn enabled.
- Next checkpoint: 00:05:00 UTC, last_success 00:00–00:05.
- initialized_at: 23/12/2026 18:44:42.333626 UTC.
- Source device/inode: 66305/302693; size checkpoint 71.890.879 bytes.
- Pending snapshots trống; ghi nhận hash checkpoint trước reboot.

```bash
# Các lệnh đối chiếu trạng thái; không chủ động stop hay reboot khi chỉ xem lại báo cáo.
date -u; hostname; uptime
cat /proc/sys/kernel/random/boot_id
systemctl is-active suricata.service suricata-health.service amazon-cloudwatch-agent.service
systemctl is-enabled suricata-s3-upload.timer
sudo cat /var/lib/suricata-s3-upload/checkpoint.json
sudo sha256sum /var/lib/suricata-s3-upload/checkpoint.json
sudo ls -lah /var/lib/suricata-s3-upload/pending/
```

<a id="evidence-83"></a>

![Ảnh 83 – Ghi nhận Boot ID, dịch vụ, checkpoint và pending trước reboot.](../../evidence/week-03/s3-log-storage/screenshots/83-sensor-s3-pre-reboot-verification.png)

*Ảnh 83 – Ghi nhận Boot ID, dịch vụ, checkpoint và pending trước reboot.*

#### 5.8.10.2. Post-reboot services

Thực hiện sudo reboot trong lab, kết nối lại bằng Session Manager. Không tự start/enable lại Timer trước khi kiểm tra để bảo toàn ý nghĩa bài test autostart.

| Hạng mục | Sau reboot |
| --- | --- |
| Thời gian xác minh | 2026-12-24 00:16:25 UTC |
| Boot ID | `0f2ce211-853d-4427-b583-5ea8756560d8` |
| Hostname | ip-10-20-2-20 |
| Uptime | 0 phút tại lúc kiểm tra |
| Suricata | active |
| Health service | active |
| CloudWatch Agent | active |
| Timer enabled / active | enabled / active |
| Health endpoint | HTTP 200, status healthy, suricata active |

Boot ID khác trước reboot, chứng minh đã có lần boot mới.

<a id="evidence-84"></a>

![Ảnh 84 – Boot ID mới, các dịch vụ và Timer tự hoạt động, Health trả HTTP 200.](../../evidence/week-03/s3-log-storage/screenshots/84-sensor-s3-post-reboot-service-verification.png)

*Ảnh 84 – Boot ID mới, các dịch vụ và Timer tự hoạt động, Health trả HTTP 200.*

#### 5.8.10.3. Checkpoint continuity và automatic execution

Journal của boot mới:

```bash
sudo journalctl -b -u suricata-s3-upload.service --no-pager | grep -E 'Starting |Checkpoint:|Window 1:|Completed windows:|Next checkpoint:|PASS: Scheduler execution completed|Finished |FAIL:'
```

| Lần chạy UTC ngày 24/12 | Checkpoint trước | Window | Checkpoint sau | Kết quả |
| --- | --- | --- | --- | --- |
| 00:15:35–00:15:40 | 00:05 | 00:05–00:10 | 00:10 | PASS |
| 00:20:00–00:20:02 | 00:10 | 00:10–00:15 | 00:15 | PASS |

Lần đầu chạy ngay sau reboot phù hợp với lịch đã bỏ lỡ và timer Persistent; lần tiếp theo chạy đúng calendar. Checkpoint kiểm tra sau batch có next_start 00:15 và initialized_at không đổi, device/inode vẫn 66305/302693, root:root mode 600, pending trống. Hash checkpoint có thể thay đổi hợp lệ khi checkpoint tiến; không yêu cầu hash trước/sau reboot giống nhau nếu đã xử lý window mới.

<a id="evidence-85"></a>

![Ảnh 85 – Checkpoint tiếp tục từ trạng thái cũ, quyền file và inode nguồn được duy trì.](../../evidence/week-03/s3-log-storage/screenshots/85-sensor-s3-post-reboot-checkpoint-continuity.png)

*Ảnh 85 – Checkpoint tiếp tục từ trạng thái cũ, quyền file và inode nguồn được duy trì.*

<a id="evidence-86"></a>

![Ảnh 86 – Journal boot mới chứng minh hai lần Scheduler tự động tiếp tục đúng window.](../../evidence/week-03/s3-log-storage/screenshots/86-sensor-s3-post-reboot-automatic-execution.png)

*Ảnh 86 – Journal boot mới chứng minh hai lần Scheduler tự động tiếp tục đúng window.*

**Kết luận reboot:** Dịch vụ và Timer tự phục hồi, xử lý tiếp từ checkpoint đã có thay vì reset. Chỉ chứng minh khả năng phục hồi của log đã được ghi và trạng thái trong lần thử này; không chứng minh Sensor thu thập được lưu lượng trong khoảng hệ điều hành chưa chạy.

## 5.9. Kiểm thử End-to-End tự động

### 5.9.1. Mục tiêu và điều kiện đánh giá

Kiểm thử tạo dữ liệu mới, xác minh luồng Client → Web → Traffic Mirroring → Suricata → CloudWatch và S3 mà không gọi Scheduler/uploader thủ công. Tất cả điều kiện dưới đây được kiểm tra trong một cửa sổ UTC cố định:

- Client nhận HTTP 200 với nội dung test an toàn đã được thiết lập tại Web Server.
- Suricata ghi nhận ba alert dự kiến của SID 2100498.
- CloudWatch nhận đủ ba alert với Flow ID tương ứng.
- Timer kích hoạt service, Scheduler xử lý tất cả alert trong cửa sổ, kể cả alert bổ sung.
- Upload HTTP 200; xác minh object, metadata, versioning, SSE-S3, checksum.
- Checkpoint tiến đúng window và snapshot được dọn.
- Tải object về, giải nén, kiểm tra toàn bộ byte với file log local, đối chiếu Timestamp, Flow ID, Signature ID và số lần xuất hiện với CloudWatch.

### 5.9.2. Precheck trên Sensor

```bash
date -u; hostname; uptime
systemctl is-active suricata.service suricata-health.service amazon-cloudwatch-agent.service suricata-s3-upload.timer
systemctl list-timers --all suricata-s3-upload.timer --no-pager
sudo cat /var/lib/suricata-s3-upload/checkpoint.json
sudo ls -lah /var/lib/suricata-s3-upload/pending/
```

Lúc 00:23:05 UTC ngày 24/12/2026, bốn dịch vụ/Timer đều active, checkpoint 00:15 UTC, Timer next 00:25, pending trống.

<a id="evidence-87"></a>

![Ảnh 87 – Precheck của hệ thống tự động trước khi tạo traffic mới.](../../evidence/week-03/s3-log-storage/screenshots/87-sensor-s3-automatic-e2e-precheck.png)

*Ảnh 87 – Precheck của hệ thống tự động trước khi tạo traffic mới.*

### 5.9.3. Xác định signature và URL kiểm thử

Từ các alert lịch sử của SID 2100498, xem lại flow ID và HTTP transaction đã ghi nhận để tìm đúng URL test trước đó.

```bash
sudo jq -c 'select(.event_type == "alert" and .alert.signature_id == 2100498) | {timestamp, flow_id, src_ip, dest_ip, signature: .alert.signature, http}' /var/log/suricata/eve.json | tail -n 3
sudo jq -c 'select(.event_type == "http" and (.flow_id == 440031992968096 or .flow_id == 1035050856206670 or .flow_id == 1631212399555847)) | {timestamp, flow_id, src_ip, dest_ip, http}' /var/log/suricata/eve.json
```

| Thuộc tính | Giá trị |
| --- | --- |
| Signature ID | 2100498 |
| Signature | GPL ATTACK_RESPONSE id check returned root |
| HTTP test URL trước đó | `http://10.20.1.20/positive.txt` |
| Request source / destination | 10.20.1.10 → 10.20.1.20 |
| Alert source / destination | 10.20.1.20 → 10.20.1.10 |
| Nội dung phản hồi | Chuỗi tĩnh uid=0(root), 12 bytes |

Đây là kịch bản positive test do sinh viên dựng trong mạng lab của mình, sử dụng tệp tĩnh có nội dung khớp signature. Không thực hiện chiếm quyền root hoặc khai thác Web Server. Chiều IP của HTTP request và chiều IP alert khác nhau vì signature khớp ở phản hồi từ Web Server.

<a id="evidence-88"></a>

![Ảnh 88 – Xác định ba alert lịch sử SID 2100498 dùng để lựa chọn kịch bản E2E.](../../evidence/week-03/s3-log-storage/screenshots/88-sensor-s3-e2e-signature-verification.png)

*Ảnh 88 – Xác định ba alert lịch sử SID 2100498 dùng để lựa chọn kịch bản E2E.*

### 5.9.4. Tạo ba HTTP request từ EC2 Client

Thực hiện trên EC2 Client (không phải Sensor):

```bash
hostname; date -u
TEST_ID=$(date -u '+%Y%m%dT%H%M%SZ')
echo "Test ID: $TEST_ID"
for i in 1 2 3; do
  echo "===== REQUEST $i ====="
  date -u
  curl -i --max-time 5 "http://10.20.1.20/positive.txt?week3-s3-e2e=${TEST_ID}-positive-${i}"
  echo
  sleep 2
done
```

Test ID thực tế: `20261224T002637Z`. Ba lần gửi request lúc 00:26:52, 00:26:54 và 00:26:56 UTC, đều nhận HTTP/1.1 200 OK, nội dung text/plain 12 bytes, nginx phục vụ tệp tĩnh. Query string giúp định danh đợt test khi phân tích HTTP log.

<a id="evidence-89"></a>

![Ảnh 89 – EC2 Client tạo ba HTTP request, nhận đủ ba phản hồi 200 OK.](../../evidence/week-03/s3-log-storage/screenshots/89-client-s3-automatic-e2e-traffic-generation.png)

*Ảnh 89 – EC2 Client tạo ba HTTP request, nhận đủ ba phản hồi 200 OK.*

### 5.9.5. Xác minh alert local

Trên Sensor:

```bash
sudo jq -c 'select(.event_type == "http" and ((.http.url // "") | contains("week3-s3-e2e="))) | {timestamp, flow_id, src_ip, dest_ip, url: .http.url, status: .http.status}' /var/log/suricata/eve.json | tail -n 3
sudo jq -c 'select(.event_type == "alert" and .alert.signature_id == 2100498) | {timestamp, flow_id, src_ip, dest_ip, signature_id: .alert.signature_id, signature: .alert.signature}' /var/log/suricata/eve.json | tail -n 6
```

Kết quả ba alert mới:

| STT | Timestamp UTC ngày 24/12/2026 | Flow ID | SID |
| --- | --- | --- | --- |
| 1 | 00:26:52.580269 | 1364709157172457 | 2100498 |
| 2 | 00:26:54.591127 | 1691483927668211 | 2100498 |
| 3 | 00:26:56.600293 | 41857281236267 | 2100498 |

Tại thời điểm đọc HTTP events, chỉ hiển thị được hai HTTP transaction mới (request 2 và 3). Phía Client vẫn nhận đủ ba phản hồi 200 và Sensor ghi nhận đủ ba alert mới. Không khẳng định đã xác minh đầy đủ HTTP transaction của request đầu ở bước này. Bước đối chiếu cuối cùng dựa theo các alert thực tế, không dựa vào giả định mỗi request có đúng một event HTTP hay một alert.

<a id="evidence-90"></a>

![Ảnh 90 – Alert local và HTTP event được quan sát ngay sau lần tạo traffic.](../../evidence/week-03/s3-log-storage/screenshots/90-sensor-s3-automatic-e2e-alert-detection.png)

*Ảnh 90 – Alert local và HTTP event được quan sát ngay sau lần tạo traffic.*

### 5.9.6. Xác minh trên Amazon CloudWatch

Sử dụng Boto3 Logs `filter_log_events` với đúng log group/stream, startTime/endTime theo mili giây UTC của window 00:25–00:30. Đọc từng message JSON, lọc event_type alert, SID 2100498 và ba Flow ID dự kiến. Dùng paginator để không bỏ sót trang kết quả.

| Điều kiện | Kết quả |
| --- | --- |
| Expected alerts | 3 |
| Matching alerts | 3 |
| Unique flow IDs | 3 |
| Missing flow IDs | [] |
| Sensor và CloudWatch Flow IDs | PASS |

Cả ba timestamp khớp với log local. Bước này chỉ truy vấn **ba alert kiểm thử SID 2100498**, chưa phải kiểm tra toàn bộ alert trong window. Phần sau sẽ xác minh cả alert bổ sung.

<a id="evidence-91"></a>

![Ảnh 91 – CloudWatch nhận 3/3 alert SID 2100498 với Flow ID và timestamp tương ứng.](../../evidence/week-03/s3-log-storage/screenshots/91-sensor-s3-e2e-cloudwatch-verification.png)

*Ảnh 91 – CloudWatch nhận 3/3 alert SID 2100498 với Flow ID và timestamp tương ứng.*

### 5.9.7. Timer tự động upload

#### 5.9.7.1. Xác định window và thời điểm xử lý

Cả ba alert thuộc window `[2026-12-24T00:25:00Z, 2026-12-24T00:30:00Z)`.

| Mốc UTC ngày 24/12 | Giờ Việt Nam | Ý nghĩa |
| --- | --- | --- |
| 00:25 | 07:25 | Bắt đầu window |
| 00:26:52–00:26:56 | 07:26:52–07:26:56 | Alert mới được sinh |
| 00:30 | 07:30 | Kết thúc window, chưa đủ grace 120 giây |
| 00:32 | 07:32 | Window đủ điều kiện thời gian |
| 00:35 | 07:35 | Tick kế tiếp của Timer, bắt đầu upload |
| 00:35:02–03 | 07:35:02–03 | Service hoàn thành; S3 LastModified được ghi nhận |

```mermaid
sequenceDiagram
    participant C as Client
    participant W as Web
    participant S as Sensor
    participant CW as CloudWatch
    participant T as Timer/Scheduler
    participant B as S3
    C->>W: 3 HTTP GET (00:26:52–56 UTC)
    W-->>C: HTTP 200, nội dung kiểm thử
    W-->>S: Mirrored traffic
    S->>S: Ghi 4 alert vào eve.json
    S-->>CW: Chuyển alert
    Note over T: 00:30: window kết thúc; chờ grace
    Note over T: 00:35: tick tiếp theo
    T->>S: Trích xuất window 00:25–00:30
    T->>B: Upload GZIP 717 bytes
    B-->>T: HTTP 200, xác minh object
    T->>T: Checkpoint 00:30, dọn snapshot
```

Tại thời điểm 00:32, journal phạm vi 00:35–00:39:59 chưa có dữ liệu (No entries) và checkpoint vẫn 00:25; đây là kết quả bình thường vì chưa tới tick 00:35. Không can thiệp thủ công. Khi đến tick, kiểm tra lại:

```bash
sudo journalctl -b -u suricata-s3-upload.service --since "2026-12-24 00:35:00 UTC" --until "2026-12-24 00:39:59 UTC" --no-pager
```

#### 5.9.7.2. Kết quả Scheduler và upload

Scheduler bắt đầu 00:35:00.819 UTC với checkpoint 00:25, eligible_end 00:30, planned/pending windows = 1. Snapshot lúc 00:35:02 chứa **4 alert**, gồm 3 SID 2100498 và 1 SID 2210044. Không loại bỏ alert thứ tư chỉ vì kịch bản tích cực dự kiến ba alert: mục tiêu của Scheduler là lưu mọi alert trong window.

| Thuộc tính | Kết quả |
| --- | --- |
| Original size | 3.617 bytes |
| Compressed size | 717 bytes |
| Saved size | 2.900 bytes |
| Size reduction | 80,18% |
| Compression ratio | 5,04:1 |
| GZIP integrity | PASS |
| HTTP upload status | 200 |
| Object size/content type/encryption/version/checksum/metadata | PASS |
| Uploader completed successfully | PASS |
| Checkpoint advanced | 00:30 |
| Processed snapshot removed | PASS |
| Completed windows | 1 |
| Scheduler completed at | 00:35:02.928 UTC |
| CPU time trong journal | 2,057 giây (không phải wall-clock latency) |

Thời gian từ mốc alert tới S3 LastModified 00:35:03 vào khoảng 8 phút 6–10 giây. Độ trễ này chủ yếu bao gồm chờ window/grace/chu kỳ Timer, không phải thời gian truyền dữ liệu qua S3; chỉ là phép tính trên mốc LastModified có độ phân giải giây ở lần thử, không phải thống kê latency tổng quát.

<a id="evidence-92"></a>

![Ảnh 92 – Journal tự động upload 4 alert, GZIP 717 bytes, HTTP 200, checkpoint và Scheduler hoàn thành.](../../evidence/week-03/s3-log-storage/screenshots/92-sensor-s3-e2e-automatic-upload-journal.png)

*Ảnh 92 – Journal tự động upload 4 alert, GZIP 717 bytes, HTTP 200, checkpoint và Scheduler hoàn thành.*

#### 5.9.7.3. Checkpoint sau khi upload

```bash
sudo cat /var/lib/suricata-s3-upload/checkpoint.json
sudo ls -lah /var/lib/suricata-s3-upload/pending/
```

| Field | Giá trị thực tế |
| --- | --- |
| next_start | 2026-12-24T00:30:00Z |
| last_success.start | 2026-12-24T00:25:00Z |
| last_success.end | 2026-12-24T00:30:00Z |
| last_success.completed_at | 2026-12-24T00:35:02.919163+00:00 |
| initialized_at | 2026-12-23T18:44:42.333626+00:00 |
| source_device / source_inode | 66305 / 302693 |
| source_size | 73.543.159 bytes |
| pending/ | Trống |

<a id="evidence-93"></a>

![Ảnh 93 – Checkpoint đã tiến đúng 00:30 và snapshot được dọn tự động.](../../evidence/week-03/s3-log-storage/screenshots/93-sensor-s3-e2e-automatic-checkpoint-verification.png)

*Ảnh 93 – Checkpoint đã tiến đúng 00:30 và snapshot được dọn tự động.*

### 5.9.8. Xác minh độc lập S3 Object và Metadata

Object mới thuộc partition ngày 24/12 (khác object production đầu tiên của ngày 23/12):

```text
suricata/alerts/sensor=i-0818a0f51591b1f47/year=2026/month=12/day=24/alerts-20261224T002500Z-20261224T003000Z-f103a0cd21c09e1f05d5757ff7f3f735338508085ca1ba85679060b81d83d7a1.jsonl.gz
```

| Thuộc tính | Giá trị |
| --- | --- |
| Bucket | suricata-evidence-24110349 |
| HTTP Status | 200 |
| Content Length | 717 bytes |
| Content Type | application/gzip |
| Storage Class | STANDARD |
| Encryption | AES256 |
| Version ID | `l0SZ7ZugYhdUpS1arNphwzEQEkpwcNm6` |
| ETag | `f7c9e85f48c88c867b0f1f441b689cc0` |
| LastModified | 2026-12-24 00:35:03 UTC |
| Checksum SHA-256 | `8QOgzSHAnh8F1XV/9/P3NTOFCAhcobqFZBguB2D16E=` |

Metadata đã xác minh:

| Key | Value |
| --- | --- |
| alert-count | 4 |
| event-type | alert |
| format | jsonl |
| compression | gzip |
| sensor-id | i-0818a0f51591b1f47 |
| source | suricata-sensor |
| start-time | 2026-12-24T00:25:00Z |
| end-time | 2026-12-24T00:30:00Z |
| original-sha256 | `21841154bde038dafaf2593f1addab72191f620159975535332c6cceb304b7fc` |
| sha256 | `f103a0cd21c09e1f05d5757ff7f3f735338508085ca1ba85679060b81d83d7a1` |

Lệnh đối chiếu read-only qua boto3:

```bash
sudo /opt/suricata/s3-venv/bin/python - <<'PY'
import boto3

s3 = boto3.client("s3", region_name="us-east-1")
bucket = "suricata-evidence-24110349"
key = (
    "suricata/alerts/sensor=i-0818a0f51591b1f47/"
    "year=2026/month=12/day=24/"
    "alerts-20261224T002500Z-20261224T003000Z-"
    "f103a0cd21c09e1f05d5757ff7f3f735338508085ca1ba85679060b81d83d7a1.jsonl.gz"
)
obj = s3.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
for field in ["ContentLength", "ContentType", "LastModified",
              "ServerSideEncryption", "VersionId", "ETag", "ChecksumSHA256"]:
    print(field, obj.get(field))
for name, value in sorted(obj["Metadata"].items()):
    print(name, value)
PY
```

Bài test đã kiểm tra 8/8 điều kiện PASS: HTTP status, size, content type, SSE-S3 encryption, object có Version ID, Version ID trùng journal, checksum present, alert count metadata = 4. Checksum được tính lại từ byte tải về ở bước kế tiếp, không chỉ kiểm tra hiện diện.

<a id="evidence-94"></a>

![Ảnh 94 – HeadObject xác minh độc lập object mới, metadata và 8/8 validation PASS.](../../evidence/week-03/s3-log-storage/screenshots/94-sensor-s3-e2e-automatic-object-verification.png)

*Ảnh 94 – HeadObject xác minh độc lập object mới, metadata và 8/8 validation PASS.*

### 5.9.9. Kiểm tra tính toàn vẹn và đối chiếu Sensor – CloudWatch – S3

#### 5.9.9.1. Phương pháp kiểm tra

Sử dụng S3 GetObject với ChecksumMode=ENABLED để tải object vào bộ nhớ, giải nén bằng Python gzip, kiểm tra SHA-256 nén và gốc. Đọc file EVE JSON local trong giới hạn kích thước lấy tại thời điểm bắt đầu, lọc mọi alert trong cùng window, nối lại chính xác byte gốc. So sánh nội dung byte và các nhóm SID.

Sau đó truy vấn CloudWatch log group/stream trong cùng phạm vi timestamp, dùng Counter của bộ `(timestamp, flow_id, signature_id)` để đối chiếu đủ các lần xuất hiện, không chỉ tập ID duy nhất. Nếu hai alert dùng chung Flow ID nhưng khác SID vẫn được tính thành hai alert. Chỉ so sánh byte tuyệt đối giữa Sensor và S3; CloudWatch được đối chiếu theo danh tính event và số lượng, không chứng minh byte CloudWatch message giống nguyên file JSONL.

Khối lệnh read-only dưới đây tái hiện các kiểm tra chính của bài test cuối, sử dụng các dữ liệu chuẩn ghi nhận trong journal:

```bash
sudo /opt/suricata/s3-venv/bin/python - <<'PY'
import base64
import boto3
import gzip
import hashlib
import json
import os
from collections import Counter
from datetime import datetime

bucket = "suricata-evidence-24110349"
prefix = "suricata/alerts/sensor=i-0818a0f51591b1f47/year=2026/month=12/day=24/"
expected_gz = "f103a0cd21c09e1f05d5757ff7f3f735338508085ca1ba85679060b81d83d7a1"
expected_raw = "21841154bde038dafaf2593f1addab72191f620159975535332c6cceb304b7fc"
key = prefix + "alerts-20261224T002500Z-20261224T003000Z-" + expected_gz + ".jsonl.gz"
start = datetime.fromisoformat("2026-12-24T00:25:00+00:00")
end = datetime.fromisoformat("2026-12-24T00:30:00+00:00")
expected_flows = {1364709157172457, 1691483927668211, 41857281236267}

s3 = boto3.client("s3", region_name="us-east-1")
obj = s3.get_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
with obj["Body"] as body:
    compressed = body.read()

raw = gzip.decompress(compressed)
gz_hash = hashlib.sha256(compressed).hexdigest()
raw_hash = hashlib.sha256(raw).hexdigest()
checksum = base64.b64encode(hashlib.sha256(compressed).digest()).decode()
s3_events = [json.loads(line) for line in raw.splitlines() if line.strip()]

local_lines = []
with open("/var/log/suricata/eve.json", "rb") as source:
    remaining = os.fstat(source.fileno()).st_size
    while remaining > 0:
        line = source.readline(remaining)
        if not line:
            break
        remaining -= len(line)
        if not line.endswith(b"\n"):
            break
        event = json.loads(line)
        if event.get("event_type") != "alert":
            continue
        when = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
        if start <= when < end:
            local_lines.append(line)

local_raw = b"".join(local_lines)
local_events = [json.loads(line) for line in local_lines]
stats = Counter(e["alert"]["signature_id"] for e in s3_events)
checks = {
    "Compressed size": len(compressed) == 717,
    "Original size": len(raw) == 3617,
    "GZIP decompression": True,
    "Compressed SHA-256": gz_hash == expected_gz,
    "Original SHA-256": raw_hash == expected_raw,
    "Compressed SHA-256 metadata": gz_hash == obj["Metadata"].get("sha256"),
    "Original SHA-256 metadata": raw_hash == obj["Metadata"].get("original-sha256"),
    "S3 checksum": checksum == obj.get("ChecksumSHA256"),
    "Expected alert count": len(s3_events) == 4,
    "Expected signature statistics": stats == Counter({2100498: 3, 2210044: 1}),
    "Local SHA-256 matches S3": hashlib.sha256(local_raw).hexdigest() == raw_hash,
    "Local and S3 bytes identical": local_raw == raw,
}
print("===== INTEGRITY VALIDATION =====")
for name, passed in checks.items():
    print(name, "PASS" if passed else "FAIL")

logs = boto3.client("logs", region_name="us-east-1")
cw_events = []
for page in logs.get_paginator("filter_log_events").paginate(
    logGroupName="/aws/lab/suricata-ids/alerts",
    logStreamNames=["suricata-sensor-i-0818a0f51591b1f47"],
    startTime=int(start.timestamp() * 1000),
    endTime=int(end.timestamp() * 1000),
):
    for record in page.get("events", []):
        try:
            event = json.loads(record["message"])
        except (ValueError, TypeError):
            continue
        if event.get("event_type") == "alert":
            cw_events.append(event)

def identity(event):
    return (event["timestamp"], event["flow_id"], event["alert"]["signature_id"])

def selected(events):
    return Counter(identity(e) for e in events
                   if e["flow_id"] in expected_flows
                   and e["alert"]["signature_id"] == 2100498)

a, b, c = map(selected, (local_events, cw_events, s3_events))
test_match = a == b == c and sum(a.values()) == 3 and {e[1] for e in a} == expected_flows
full_match = (Counter(map(identity, local_events)) ==
              Counter(map(identity, cw_events)) ==
              Counter(map(identity, s3_events)))
print("===== THREE-WAY COMPARISON =====")
print("Total alerts (Sensor / CloudWatch / S3):",
      len(local_events), len(cw_events), len(s3_events))
print("Test alerts (Sensor / CloudWatch / S3):", sum(a.values()), sum(b.values()), sum(c.values()))
print("Three test alerts matched:", "PASS" if test_match else "FAIL")
print("All window alert identities matched:", "PASS" if full_match else "FAIL")
print("S3 data integrity:", "PASS" if all(checks.values()) else "FAIL")
if not (all(checks.values()) and test_match and full_match):
    raise SystemExit("NOTICE: Review failed validation checks")
print("PASS: Full end-to-end verification completed")
PY
```

Lệnh trên cần đúng nguồn log lịch sử, quyền S3 GetObject/CloudWatch FilterLogEvents và thông tin lab còn hiệu lực; nếu file nguồn đã bị rotate, dữ liệu hết retention hoặc có late event, không tự ý giả định kết quả vẫn giống lần thử trước.

#### 5.9.9.2. Kết quả độc lập – Data Integrity

| Phép kiểm tra | Kết quả |
| --- | --- |
| Compressed size = 717 | PASS |
| Original size = 3617 | PASS |
| GZIP decompression | PASS |
| Compressed SHA-256 | PASS |
| Original SHA-256 | PASS |
| Compressed SHA-256 metadata | PASS |
| Original SHA-256 metadata | PASS |
| S3 checksum | PASS |
| Expected alert count = 4 | PASS |
| Expected signature statistics | PASS |
| Local SHA-256 matches S3 | PASS |
| Local and S3 bytes identical | PASS |

**12/12 PASS.** Local data và dữ liệu giải nén từ S3 đều 3.617 bytes, hash gốc giống nhau và so sánh nội dung bằng byte thành công. Checksum Base64 tính từ file nén khớp giá trị S3.

<a id="evidence-95"></a>

![Ảnh 95 – Dữ liệu tải từ S3, GZIP, SHA-256, checksum và 12/12 validation toàn vẹn PASS.](../../evidence/week-03/s3-log-storage/screenshots/95-sensor-s3-e2e-data-integrity-verification.png)

*Ảnh 95 – Dữ liệu tải từ S3, GZIP, SHA-256, checksum và 12/12 validation toàn vẹn PASS.*

#### 5.9.9.3. Đối chiếu ba nơi

| Chỉ số | Sensor (eve.json) | CloudWatch | Amazon S3 |
| --- | ---: | ---: | ---: |
| Tổng alert trong window | 4 | 4 | 4 |
| Alert SID 2100498 | 3 | 3 | 3 |
| Alert SID 2210044 | 1 | 1 | 1 |
| Ba Flow ID kiểm thử có đủ | Có | Có | Có |

| Flow ID kiểm thử | SID | Sensor | CloudWatch | S3 |
| --- | --- | --- | --- | --- |
| 1364709157172457 | 2100498 | True | True | True |
| 1691483927668211 | 2100498 | True | True | True |
| 41857281236267 | 2100498 | True | True | True |

**Alert bổ sung thứ tư:**

| Thuộc tính | Giá trị |
| --- | --- |
| Timestamp | 2026-12-24T00:26:52.580269+0000 |
| Flow ID | 1364709157172457 |
| SID | 2210044 |
| Signature | SURICATA STREAM Packet with invalid timestamp |
| Có trong CloudWatch | True |
| Có trên Sensor và S3 | Đã đối chiếu |

Alert thứ tư có cùng timestamp và flow ID với alert test thứ nhất nhưng SID khác. Đây là một event khác, không phải object upload trùng. Bài test xác minh đầy đủ số lượng và danh tính của cả bốn alert, không chẩn đoán nguyên nhân gốc của STREAM invalid timestamp từ riêng signature. Cần dữ liệu packet/stream sâu hơn nếu muốn kết luận về nguyên nhân.

Kết quả terminal:

```text
Three test alerts matched: PASS
All window alert identities matched: PASS
S3 data integrity: PASS

PASS: Full end-to-end verification completed
```

<a id="evidence-96"></a>

![Ảnh 96 – Đối chiếu đủ 4 alert giữa Sensor, CloudWatch và S3; 3 Flow ID test và alert bổ sung đều khớp.](../../evidence/week-03/s3-log-storage/screenshots/96-sensor-s3-e2e-three-way-verification.png)

*Ảnh 96 – Đối chiếu đủ 4 alert giữa Sensor, CloudWatch và S3; 3 Flow ID test và alert bổ sung đều khớp.*

**Kết luận hạng mục 5.9:** Hoàn thành kiểm thử tự động trong lab. Không dùng thao tác start Service hoặc gọi uploader thủ công để tạo object 00:25–00:30. Timer là cơ chế kích hoạt upload, checkpoint tiến đúng và dữ liệu tải lại từ S3 khớp local, cùng danh tính alert trên CloudWatch.

## 6. Tổng hợp kết quả thực nghiệm

### 6.1. So sánh nén và lưu trữ

| Lần kiểm thử | Prefix / phạm vi | Alert | JSONL (bytes) | GZIP (bytes) | Tiết kiệm | Giảm (%) | Tỷ lệ nén |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Historical manual (gzip CLI) | tests/manual-upload | 74 | 67.577 | 4.367 | 63.210 | 93,54 | 15,47:1 |
| Historical uploader (Python) | tests/script-upload | 74 | 67.577 | 4.113 | 63.464 | 93,91 | 16,43:1 |
| Production batch 23/12 | alerts, 16:20–16:25 | 3 | 2.813 | 611 | 2.202 | 78,28 | 4,60:1 |
| Automatic E2E 24/12 | alerts, 00:25–00:30 | 4 | 3.617 | 717 | 2.900 | 80,18 | 5,04:1 |

Các hàng manual và Python là hai cách nén cùng 74 bản ghi lịch sử, không cộng chúng thành 148 cảnh báo riêng. Hai object production được xác minh là các cửa sổ khác nhau, tổng 7 bản ghi đã chứng minh trong **hai object cụ thể**. Timer tiếp tục hoạt động nên tổng object của Bucket có thể tăng; không coi 2 là số object bất biến toàn Bucket. Tỷ lệ nén của các mẫu không đại diện tổng chi phí AWS; chưa đo chi phí request, lưu trữ theo dung lượng/thời gian, version cũ hoặc transfer.

```mermaid
xychart-beta
    title "Kích thước JSONL và GZIP của từng mẫu (bytes)"
    x-axis ["Manual 74", "Python 74", "Batch 3", "E2E 4"]
    y-axis "Bytes" 0 --> 70000
    bar [67577, 67577, 2813, 3617]
    bar [4367, 4113, 611, 717]
```

Trong biểu đồ, cột đầu của mỗi nhóm là JSONL trước nén; cột thứ hai là file GZIP. Bảng chứa giá trị đầy đủ để đối chiếu kể cả khi cột mẫu nhỏ khó phân biệt trên cùng trục.

### 6.2. Ma trận các bài kiểm thử

| Nhóm | Tiêu chí | Kết quả quan sát | Ảnh |
| --- | --- | --- | --- |
| S3/IAM | Bucket tồn tại, quyền truy cập hợp lệ | HTTP 200, SSE-S3/Versioning/BPA xác minh | 01–11 |
| Export | 74 alert, không sửa bản ghi gốc | PASS; 67.577 bytes | 12–16 |
| Manual upload | Object và metadata truy cập được | HTTP 200 | 17–22 |
| Python uploader | Dry-run, upload, SKIP, tập rỗng | PASS | 23–32 |
| Restore | Tải lại hai object, so sánh byte/hash | PASS | 33–35 |
| Readiness | SDK production, venv, file nguồn | PASS các điều kiện đã kiểm tra | 36–40a, 44 |
| Time calculation | 8 tình huống | 8/8 PASS | 45–47 |
| Deploy | Hash và cài Scheduler | PASS | 48–50 |
| Scheduler dry-run | Không thay checkpoint / production | PASS | 51–53 |
| Production single/batch | 13 window, 3 alert / 1 object | PASS | 54–60 |
| Retry | Lỗi giả lập giữ cp/snapshot; retry SKIP | PASS | 61–62 |
| File lock | Ngăn instance song song | PASS | 63 |
| Conditional write | HTTP 200, duplicate HTTP 412 | 12/12 PASS | 64 |
| Service | Syntax/cấu hình và lần chạy đầu | PASS; 12 window | 65–72 |
| Timer | Calendar, tự kích hoạt | PASS | 73–81 |
| Backlog | 52 window giảm đến 0 đủ điều kiện | PASS tại lần đo cuối | 82 |
| Reboot | Boot ID mới, cp continuity, autostart | PASS | 83–86 |
| E2E | 3 test alert + 1 alert bổ sung | 4/4 tại ba nơi | 87–96 |
| S3 metadata E2E | 8 điều kiện | 8/8 PASS | 94 |
| Integrity E2E | 12 điều kiện | 12/12 PASS | 95 |
| Three-way E2E | Đối chiếu bộ timestamp, flow ID, SID | PASS | 96 |

### 6.3. Đối chiếu yêu cầu và kết quả

- **Lưu trữ bảo mật:** đã xác minh SSE-S3, version ID, block public access của Bucket và truy cập bằng IAM instance role tại lab. Chưa xác minh Object Lock, chính sách IAM tối thiểu riêng cho Sensor hoặc tất cả access pattern.
- **Tối ưu dung lượng:** mẫu kiểm thử giảm 78,28–93,91% dung lượng sau nén; chỉ lưu alert. Không tính tỷ lệ alert-only 98,40% vào tỷ lệ nén hoặc tiền tiết kiệm thực tế.
- **Tự động hóa:** Service/Timer hoạt động, cửa sổ định kỳ và backlog processing được kiểm thử trên EC2 thật.
- **Phục hồi:** kiểm thử giữ checkpoint/snapshot khi lỗi giả lập, retry, file lock, conditional write và reboot đều đạt theo từng tình huống.
- **Khả năng kiểm tra lại:** Object có metadata, hash và checksum; đã tải về giải nén và kiểm tra byte; đối chiếu danh tính alert trên CloudWatch và Sensor.
- **Giới hạn phạm vi:** chưa thử toàn bộ loại lỗi, tải cao, rotation dài hạn hoặc multi-Sensor. Chỉ kết luận hoàn thành kỹ thuật trong phạm vi bài thử đã ghi nhận.

## 7. Vận hành và xử lý sự cố

### 7.1. Lệnh kiểm tra thường xuyên (read-only)

Các lệnh sau chạy trên Sensor bằng AWS Session Manager:

```bash
date -u
systemctl is-active suricata.service suricata-health.service amazon-cloudwatch-agent.service suricata-s3-upload.timer
systemctl is-enabled suricata-s3-upload.timer
systemctl list-timers --all suricata-s3-upload.timer --no-pager
systemctl show suricata-s3-upload.service --no-pager -p ActiveState -p SubState -p Result
sudo journalctl -u suricata-s3-upload.service --no-pager -n 60
sudo cat /var/lib/suricata-s3-upload/checkpoint.json
sudo stat -c '%U:%G %a %s %n' /var/lib/suricata-s3-upload/checkpoint.json
sudo ls -lah /var/lib/suricata-s3-upload/pending/
sudo stat -c 'Device=%d Inode=%i Size=%s' /var/log/suricata/eve.json
df -h /
```

Dry-run để xem kế hoạch, chỉ thực hiện khi không làm ảnh hưởng lock của batch đang chạy:

```bash
sudo /opt/suricata/s3-venv/bin/python /opt/suricata/scripts/scheduled-s3-upload.py --dry-run --max-windows 12
```

Các chỉ số nên theo dõi: lần thành công gần nhất, số window pending, tuổi checkpoint, số snapshot pending, lỗi uploader, dung lượng đĩa và tình trạng nguồn log. Service oneshot inactive/dead sau hoàn thành là bình thường nếu Result=success và có journal thành công; Timer mới là unit cần active/waiting liên tục. Không lấy trạng thái inactive đơn lẻ để kết luận upload lỗi.

### 7.2. Bảng xử lý các vấn đề phát sinh trong quá trình triển khai

| Hiện tượng | Nguyên nhân / chẩn đoán | Cách xử lý đã dùng hoặc khuyến nghị |
| --- | --- | --- |
| Sensor không có aws CLI | Chưa cài trên Ubuntu | Dùng Python/Boto3 trên Sensor; AWS CLI Windows cho thao tác quản lý |
| AccessDenied, explicit deny khi deploy | Credentials Windows của Lab hết hạn | Khởi động/làm mới phiên Lab hợp lệ; kiểm tra identity, thử lại, không thay IAM policy để né deny |
| Boto3 thiếu IfNoneMatch | Phiên bản hệ thống cũ | Dùng venv 1.45.7 và kiểm tra operation model; giữ nguyên Python package hệ thống |
| Hash systemd service lệch giữa Windows/Linux | CRLF hoặc thiếu newline cuối | Chuẩn hóa LF UTF-8 không BOM, so size và SHA-256 với EC2 |
| PowerShell báo không nhận RUN_START=... hoặc sudo | Chạy cú pháp Linux trong PowerShell | Chuyển đúng Session Manager của Sensor |
| Shell báo Write-Host/Get-FileHash not found | Dán lệnh PowerShell vào shell Linux | Ctrl+C nếu đang chờ continuation, quay về PowerShell Windows |
| PowerShell báo else not recognized | Dán if và else thành các lệnh rời | Dùng khối đầy đủ hoặc một dòng; xác minh file sau thao tác |
| sh báo PASS:: not found hoặc Starting: not found | Dán cả dòng kết quả terminal như lệnh | Chỉ copy khối command, không copy dấu prompt hoặc kết quả |
| systemd-analyze cảnh báo user nobody | Cấu hình health service riêng | S3 verify exit code 0; ghi nhận cảnh báo, xem xét tài khoản service chuyên dụng khi hardening |
| Health endpoint / trả 404 | Sai URL kiểm tra | Dùng /health (HTTP 200) |
| Journal No entries trước tick | Timer chưa đến lịch | Kiểm tra NEXT bằng list-timers, chờ tick, không khởi động service thủ công nếu đang test automation |
| SKIP: No alerts found | Window không có alert | Bình thường, checkpoint tiến và snapshot được dọn; không tạo GZIP rỗng |
| SKIP: Object already exists | Object hiện tại hợp lệ theo điều kiện kiểm tra | Bình thường với retry; không tạo version mới trong tình huống test |
| HTTP 412 khi conditional write | Object đã tồn tại | Xác minh lại thuộc tính object trước khi xem retry là thành công |
| Alert thêm ngoài ba alert dự kiến | Một flow có thể kích hoạt nhiều signature | Lưu tất cả alert trong window, đối chiếu theo timestamp, flow ID, SID |
| Pending windows còn lớn sau Lab restart | Nhiều window chưa xử lý | Để Timer bắt kịp theo batch tối đa 12, không nhảy checkpoint |
| Device/inode thay đổi hoặc source nhỏ hơn checkpoint | Có thể rotation/truncate/nguồn thay đổi | Dừng xử lý fail-closed khi phát hiện; bảo toàn dữ liệu và điều tra, không reset hoặc sửa checkpoint tùy tiện |

### 7.3. Quy trình bảo trì đề xuất

Trước khi thay script/unit: xác minh checksum phiên bản, lưu lại checkpoint hiện tại, dừng timer có kiểm soát và chờ batch đang chạy hoàn thành. Sau khi thay unit kiểm tra syntax và daemon-reload; đối chiếu source code, IAM và venv; dry-run trước khi bật lại Timer. Không thay checkpoint chỉ để làm sạch backlog. Nếu có file pending từ một lần lỗi, ưu tiên điều tra và retry đúng snapshot đó; không xóa snapshot khi chưa xác định trạng thái object và checkpoint.

Nếu versioning làm phát sinh nhiều version hoặc object test/staging tăng dung lượng, lập kế hoạch lifecycle riêng (chưa triển khai trong hạng mục này), phân biệt retention của bằng chứng sản xuất và dữ liệu kiểm thử; chỉ xóa theo phạm vi được cấp phép và sau khi backup/xác minh tài liệu cần giữ.

## 8. Hạn chế và hướng phát triển

1. **Log rotation và retention tại Sensor:** hiện kiểm tra device, inode và size; nếu phát hiện file thay thế/truncate sẽ dừng thay vì tự động theo dõi file rotated. Chưa hỗ trợ đọc chuỗi log xoay vòng hoặc xử lý đầy đủ rotation trong thời gian Sensor tắt; trường hợp shrink rồi regrow nhanh có thể không bị phát hiện chỉ bằng các thuộc tính này. Cần thiết kế tích hợp logrotate và quản lý retention bảo toàn dữ liệu chưa được lưu.
2. **Late event:** grace 120 giây giúp giảm sai lệch thời gian, nhưng event đến sau khi snapshot được tạo hoặc checkpoint đã tiến có thể bị bỏ qua. Cần watermark/dedup có khả năng xử lý late event nếu yêu cầu độ tin cậy cao hơn.
3. **Hiệu năng:** hiện mỗi cửa sổ có thể quét toàn file EVE JSON; khi log lớn hoặc backlog kéo dài, CPU/I/O tăng. Nên nghiên cứu lưu offset, chỉ số hoặc cấu trúc spool theo window và benchmark dưới tải.
4. **Idempotency có phạm vi:** hash và conditional write bảo vệ cùng key; snapshot giúp retry đúng byte. Không bảo đảm exactly-once tuyệt đối trong mọi điều kiện, đặc biệt khi sửa nguồn, thay snapshot hoặc tạo key khác cho cùng window. Crash giữa checkpoint commit và unlink có thể để lại snapshot mồ côi; cần quy trình cleanup an toàn.
5. **Service availability:** reboot test chứng minh khôi phục trạng thái lưu log đã có, không chứng minh thu thập được traffic khi Sensor dừng hoặc mất mạng dài hạn. Chưa benchmark nhiều chu kỳ lỗi liên tục, mất nguồn đột ngột, hoặc hard kill tại mọi bước.
6. **Multi-Sensor:** prefix theo instance ID tạo cơ sở phân tách dữ liệu; file lock hiện là local, chưa có distributed coordination hay bài test nhiều Sensor. Instance ID hiện cấu hình theo lab, cần tham số hóa cho triển khai lại.
7. **Bảo mật:** sử dụng LabRole theo quyền được cấp, chưa xây dựng IAM least-privilege riêng; không xác minh Object Lock vì quyền hạn. Không tuyên bố S3 immutable. SSE-S3 không thay cho checksum, IAM và kiểm soát truy cập.
8. **Lifecycle và chi phí:** chưa thiết lập hoặc đo hiệu quả S3 Lifecycle, transition, retention, version expiration, tổng chi phí CloudWatch/S3, API request và storage. Có thể bổ sung chính sách lưu giữ phù hợp yêu cầu môn học và thực nghiệm.
9. **Quan sát hệ thống:** nên bổ sung metric về checkpoint age, pending windows, upload success/failure, số byte, cảnh báo Scheduler bị lỗi hoặc không chạy, theo dõi log rotation và dung lượng đĩa. Các dashboard/alarms này chưa được xác minh ở hạng mục S3.
10. **Phạm vi E2E và signature:** bài test có 3 request, 4 alert trong một window, không đại diện mọi loại lưu lượng/rule hoặc hạ tầng production. Request đầu chưa có HTTP transaction tương ứng ở lúc truy vấn, và nguyên nhân gốc của SID 2210044 chưa được phân tích riêng. Cần mở rộng cỡ mẫu, thời gian đo và kiểm thử nhiều loại event.
11. **Đối chiếu CloudWatch:** đã xác minh danh tính event (timestamp, flow ID, SID và số lần xuất hiện) cho cả 4 alert; chưa kiểm tra toàn bộ nội dung message CloudWatch giống từng byte. Byte-level proof trong báo cáo dành riêng cho file local so với object S3 sau giải nén.

## 9. Danh sách ảnh minh chứng

Thư mục lưu ảnh: [evidence/week-03/s3-log-storage/screenshots/](../../evidence/week-03/s3-log-storage/screenshots/).

PowerShell trên máy Windows ghi nhận 102 file ảnh, bao phủ STT 01–96. Các nhóm 04a/04b, 10a/10b, 20/20a/20b, 39/39a và 40/40a tạo thêm sáu file so với 96 STT chính. Tất cả 102 ảnh được nhúng vào nội dung tương ứng ở trên, không cần chèn thủ công từng ảnh từ AWS Console.

| STT | Nội dung minh chứng | File ảnh |
| --- | --- | --- |
| [01](#evidence-01) | Kiểm tra S3 Bucket đã tồn tại trước khi tích hợp. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/01-s3-existing-bucket-verification.png) |
| [02](#evidence-02) | Truy vấn cấu hình bảo mật S3 qua AWS CLI. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/02-s3-bucket-security-cli.png) |
| [03](#evidence-03) | Danh sách object ban đầu, phân biệt object Week 1 với dữ liệu alert. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/03-s3-bucket-existing-objects.png) |
| [04a](#evidence-04a) | Bucket Versioning được bật. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/04a-s3-bucket-versioning.png) |
| [04b](#evidence-04b) | Default Encryption sử dụng SSE-S3. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/04b-s3-bucket-encryption.png) |
| [05](#evidence-05) | Cấu hình Block Public Access của Bucket. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/05-s3-bucket-public-access-block.png) |
| [06](#evidence-06) | Xác minh IAM Role gắn với EC2 Sensor. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/06-sensor-iam-role-verification.png) |
| [07](#evidence-07) | Xác minh IAM Instance Profile của Sensor. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/07-sensor-instance-profile-verification.png) |
| [08](#evidence-08) | Kiểm tra AWS CLI, Python và Boto3 trên Sensor. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/08-sensor-aws-cli-python-boto3-verification.png) |
| [09](#evidence-09) | Kiểm tra kết nối endpoint S3. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/09-sensor-s3-endpoint-connectivity.png) |
| [10a](#evidence-10a) | Đối chiếu IAM identity và nguồn credential trên Sensor. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/10a-sensor-iam-identity-verification.png) |
| [10b](#evidence-10b) | Xác minh khả năng truy cập Bucket qua AWS SDK. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/10b-sensor-s3-access-verification.png) |
| [11](#evidence-11) | Baseline prefix S3 trước khi bắt đầu lưu dữ liệu Suricata. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/11-s3-target-prefix-baseline.png) |
| [12](#evidence-12) | Kiểm tra file EVE JSON nguồn trên Sensor. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/12-sensor-source-log-verification.png) |
| [13](#evidence-13) | Xác minh số alert sau khi trích xuất trong khoảng thời gian cố định. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/13-sensor-alert-export-verification.png) |
| [14](#evidence-14) | Mẫu bản ghi alert JSONL đã trích xuất. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/14-sensor-exported-alert-sample.png) |
| [15](#evidence-15) | Thống kê hiệu quả nén GZIP của 74 alert lịch sử. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/15-sensor-gzip-compression-statistics.png) |
| [16](#evidence-16) | Xác minh GZIP hợp lệ và SHA-256 của dữ liệu trước/sau nén. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/16-sensor-gzip-sha256-integrity-verification.png) |
| [17](#evidence-17) | Kết quả gửi object thử nghiệm thủ công từ Sensor. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/17-sensor-s3-manual-upload-result.png) |
| [18](#evidence-18) | HeadObject xác minh Metadata và thuộc tính của object vừa upload. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/18-sensor-s3-object-metadata-verification.png) |
| [19](#evidence-19) | Object alert đã xuất hiện trong S3 Console. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/19-s3-uploaded-alert-object-console.png) |
| [20](#evidence-20) | Thuộc tính chung của object lưu thử nghiệm. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/20-s3-alert-object-properties.png) |
| [20a](#evidence-20a) | Overview của object GZIP trên S3. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/20a-s3-alert-object-overview.png) |
| [20b](#evidence-20b) | Thông tin encryption và checksum. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/20b-s3-alert-object-encryption-checksum.png) |
| [21](#evidence-21) | User Metadata của object. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/21-s3-alert-object-user-metadata.png) |
| [22](#evidence-22) | Version ID của object khi Bucket bật Versioning. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/22-s3-alert-object-version-verification.png) |
| [23](#evidence-23) | Kiểm tra cú pháp Python và source code trên Windows. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/23-windows-s3-upload-script-validation.png) |
| [24](#evidence-24) | Đối chiếu file trung chuyển và SHA-256 sau khi tải về Sensor. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/24-sensor-s3-upload-script-transfer-verification.png) |
| [25](#evidence-25) | Cài đặt uploader vào thư mục scripts trên Sensor. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/25-sensor-s3-upload-script-installation.png) |
| [26](#evidence-26) | Dry-run uploader: trích xuất, nén, tính hash mà không upload. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/26-sensor-s3-upload-script-dry-run.png) |
| [27](#evidence-27) | Upload thử nghiệm bằng Python uploader. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/27-sensor-s3-python-script-upload-result.png) |
| [28](#evidence-28) | Kiểm tra nhánh nhận biết object đã tồn tại, ngăn upload trùng lặp. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/28-sensor-s3-duplicate-upload-prevention.png) |
| [29](#evidence-29) | Chạy lại uploader, xác nhận không tạo thêm phiên bản. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/29-sensor-s3-repeated-upload-verification.png) |
| [30](#evidence-30) | Kiểm tra tập alert rỗng: bỏ qua upload mà vẫn trả thành công. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/30-sensor-s3-empty-alert-handling.png) |
| [31](#evidence-31) | Đối chiếu object do script tạo trên S3. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/31-s3-script-upload-object-verification.png) |
| [32](#evidence-32) | Xác minh Version ID và lịch sử phiên bản sau kiểm thử lặp lại. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/32-s3-script-upload-version-verification.png) |
| [33](#evidence-33) | Kiểm tra checksum của object tải lại từ S3. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/33-s3-alert-download-checksum-verification.png) |
| [34](#evidence-34) | So sánh JSONL phục hồi với dữ liệu xuất ban đầu. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/34-s3-restored-jsonl-integrity-verification.png) |
| [35](#evidence-35) | Đối chiếu số lượng alert và các nhóm SID sau khi phục hồi. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/35-s3-restored-alert-statistics-verification.png) |
| [36](#evidence-36) | Kiểm tra điều kiện cần trước khi tự động hóa. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/36-sensor-s3-automation-prerequisites.png) |
| [37](#evidence-37) | Kiểm tra khả năng log rotation và trạng thái hệ thống file. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/37-sensor-suricata-log-rotation-inspection.png) |
| [38](#evidence-38) | Cài đặt Python virtual environment riêng cho S3. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/38-sensor-s3-python-venv-installation.png) |
| [39](#evidence-39) | Phiên bản SDK production và khả năng conditional write. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/39-sensor-s3-production-sdk-verification.png) |
| [39a](#evidence-39a) | Kiểm tra Sensor sau khi phiên Lab được khởi động lại. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/39a-sensor-post-lab-restart-verification.png) |
| [40](#evidence-40) | Dry-run uploader bằng Boto3 production trong venv. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/40-sensor-s3-venv-dry-run-verification.png) |
| [40a](#evidence-40a) | Xác minh tổng thể điều kiện sẵn sàng trước khi chạy Scheduler. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/40a-sensor-production-readiness-verification.png) |
| [41](#evidence-41) | Tạo thư mục runtime của checkpoint với quyền truy cập hạn chế. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/41-sensor-s3-checkpoint-directory-creation.png) |
| [42](#evidence-42) | Khởi tạo checkpoint với cửa sổ đầu tiên xác định. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/42-sensor-s3-checkpoint-initialization.png) |
| [43](#evidence-43) | Kiểm tra JSON checkpoint, owner/mode và trạng thái trước xử lý. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/43-sensor-s3-checkpoint-state-verification.png) |
| [44](#evidence-44) | Kết quả kiểm tra preflight của Scheduler trước production. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/44-sensor-s3-scheduler-preflight-verification.png) |
| [45](#evidence-45) | Kiểm tra phép tính eligible end, backlog và batch. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/45-sensor-s3-time-window-calculation.png) |
| [46](#evidence-46) | Kiểm tra cú pháp, dung lượng và SHA-256 Scheduler trên Windows. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/46-windows-s3-scheduler-script-validation.png) |
| [47](#evidence-47) | Tám trường hợp unit test về tính cửa sổ thời gian. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/47-windows-s3-scheduler-time-window-unit-tests.png) |
| [48](#evidence-48) | Upload file Scheduler vào prefix staging và xác minh metadata. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/48-windows-s3-scheduler-deployment-upload.png) |
| [49](#evidence-49) | Tải file staging xuống Sensor, kiểm tra các điều kiện toàn vẹn. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/49-sensor-s3-scheduler-transfer-verification.png) |
| [50](#evidence-50) | Cài đặt Scheduler và kiểm tra source code trên Sensor. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/50-sensor-s3-scheduler-installation-verification.png) |
| [51](#evidence-51) | Dry-run Scheduler với một window. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/51-sensor-s3-scheduler-single-window-dry-run.png) |
| [52](#evidence-52) | Dry-run Scheduler với batch tối đa 12 window. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/52-sensor-s3-scheduler-batch-dry-run.png) |
| [53](#evidence-53) | Đối chiếu checkpoint và số object trước/sau dry-run. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/53-sensor-s3-scheduler-dry-run-integrity-verification.png) |
| [54](#evidence-54) | Baseline số alert của 13 window trước khi chạy production. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/54-sensor-s3-production-baseline-statistics.png) |
| [55](#evidence-55) | Chạy single window thực tế, không tạo object khi không có alert. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/55-sensor-s3-single-window-production-execution.png) |
| [56](#evidence-56) | Checkpoint tiến đến cửa sổ tiếp theo sau single window. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/56-sensor-s3-checkpoint-advancement-verification.png) |
| [57](#evidence-57) | Production batch xử lý 12 window, gồm một window có alert. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/57-sensor-s3-batch-production-execution.png) |
| [58](#evidence-58) | Xác minh số production object, Object Key và kích thước. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/58-sensor-s3-production-object-verification.png) |
| [59](#evidence-59) | Kiểm tra toàn vẹn object đầu tiên, thống kê 3 alert và Flow ID. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/59-sensor-s3-production-data-integrity-verification.png) |
| [60](#evidence-60) | Trạng thái checkpoint và pending directory sau batch production. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/60-sensor-s3-batch-checkpoint-verification.png) |
| [61](#evidence-61) | Test lỗi uploader: checkpoint được giữ nguyên, snapshot còn lại để retry. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/61-sensor-s3-scheduler-failure-recovery-test.png) |
| [62](#evidence-62) | Retry tái sử dụng snapshot; SKIP object đã tồn tại, Version ID và production checkpoint không đổi. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/62-sensor-s3-scheduler-idempotency-verification.png) |
| [63](#evidence-63) | Kiểm thử process thứ hai bị SKIP và lock có thể lấy lại sau khi giải phóng. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/63-sensor-s3-scheduler-file-locking-test.png) |
| [64](#evidence-64) | S3 conditional write: lần ghi đầu HTTP 200, duplicate bị HTTP 412, giữ nguyên object. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/64-sensor-s3-conditional-write-verification.png) |
| [65](#evidence-65) | Kiểm tra file service trên Windows với kích thước 646 bytes và SHA-256 cuối cùng. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/65-windows-s3-systemd-service-configuration.png) |
| [66](#evidence-66) | Service được cài đặt trên EC2, root:root, mode 644 và hash khớp. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/66-sensor-s3-systemd-service-installation.png) |
| [67](#evidence-67) | Kiểm tra cú pháp, daemon reload và thuộc tính Systemd Service. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/67-sensor-s3-systemd-service-validation.png) |
| [68](#evidence-68) | Dry-run trước lần chạy Systemd Service đầu tiên, 82 pending và 12 planned windows. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/68-sensor-s3-systemd-service-pre-execution.png) |
| [69](#evidence-69) | Kết quả lần thực thi Systemd Service đầu tiên. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/69-sensor-s3-systemd-service-execution.png) |
| [70](#evidence-70) | Journal cho thấy upload xử lý cửa sổ rỗng, checkpoint cập nhật, service hoàn thành. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/70-sensor-s3-systemd-service-journal.png) |
| [71](#evidence-71) | Checkpoint sau 12 window và pending directory đã được dọn. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/71-sensor-s3-systemd-service-checkpoint-verification.png) |
| [72](#evidence-72) | Production prefix vẫn có 1 object 611 bytes sau khi xử lý các window rỗng. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/72-sensor-s3-systemd-service-production-objects.png) |
| [73](#evidence-73) | Kiểm tra biểu thức calendar của Timer với 6 lần kích hoạt liên tiếp. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/73-sensor-s3-systemd-timer-calendar-verification.png) |
| [74](#evidence-74) | Timer unit được tạo và cài vào /etc/systemd/system với owner/mode/hash phù hợp. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/74-sensor-s3-systemd-timer-installation.png) |
| [75](#evidence-75) | Timer syntax exit code 0, daemon reload exit code 0 và thuộc tính Timer. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/75-sensor-s3-systemd-timer-validation.png) |
| [76](#evidence-76) | File Timer trong repository Windows, 222 bytes và SHA-256 trùng EC2. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/76-windows-s3-systemd-timer-configuration.png) |
| [77](#evidence-77) | Enable và start Timer, kích hoạt lịch tự động. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/77-sensor-s3-systemd-timer-activation.png) |
| [78](#evidence-78) | Xác minh next trigger, last trigger và trạng thái lịch của Timer. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/78-sensor-s3-systemd-timer-schedule-verification.png) |
| [79](#evidence-79) | Journal lần Timer đầu tiên tự kích hoạt service lúc 23:40 UTC. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/79-sensor-s3-timer-first-automatic-execution.png) |
| [80](#evidence-80) | Checkpoint sau các lần thực thi tự động và pending directory trống. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/80-sensor-s3-timer-automatic-checkpoint-verification.png) |
| [81](#evidence-81) | Đối chiếu hai lần Timer thực thi liên tiếp lúc 23:40 và 23:45. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/81-sensor-s3-timer-multiple-automatic-executions.png) |
| [82](#evidence-82) | Kiểm tra trạng thái phục hồi backlog của Scheduler. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/82-sensor-s3-timer-backlog-recovery-verification.png) |
| [83](#evidence-83) | Ghi nhận Boot ID, dịch vụ, checkpoint và pending trước reboot. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/83-sensor-s3-pre-reboot-verification.png) |
| [84](#evidence-84) | Boot ID mới, các dịch vụ và Timer tự hoạt động, Health trả HTTP 200. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/84-sensor-s3-post-reboot-service-verification.png) |
| [85](#evidence-85) | Checkpoint tiếp tục từ trạng thái cũ, quyền file và inode nguồn được duy trì. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/85-sensor-s3-post-reboot-checkpoint-continuity.png) |
| [86](#evidence-86) | Journal boot mới chứng minh hai lần Scheduler tự động tiếp tục đúng window. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/86-sensor-s3-post-reboot-automatic-execution.png) |
| [87](#evidence-87) | Precheck của hệ thống tự động trước khi tạo traffic mới. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/87-sensor-s3-automatic-e2e-precheck.png) |
| [88](#evidence-88) | Xác định ba alert lịch sử SID 2100498 dùng để lựa chọn kịch bản E2E. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/88-sensor-s3-e2e-signature-verification.png) |
| [89](#evidence-89) | EC2 Client tạo ba HTTP request, nhận đủ ba phản hồi 200 OK. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/89-client-s3-automatic-e2e-traffic-generation.png) |
| [90](#evidence-90) | Alert local và HTTP event được quan sát ngay sau lần tạo traffic. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/90-sensor-s3-automatic-e2e-alert-detection.png) |
| [91](#evidence-91) | CloudWatch nhận 3/3 alert SID 2100498 với Flow ID và timestamp tương ứng. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/91-sensor-s3-e2e-cloudwatch-verification.png) |
| [92](#evidence-92) | Journal tự động upload 4 alert, GZIP 717 bytes, HTTP 200, checkpoint và Scheduler hoàn thành. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/92-sensor-s3-e2e-automatic-upload-journal.png) |
| [93](#evidence-93) | Checkpoint đã tiến đúng 00:30 và snapshot được dọn tự động. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/93-sensor-s3-e2e-automatic-checkpoint-verification.png) |
| [94](#evidence-94) | HeadObject xác minh độc lập object mới, metadata và 8/8 validation PASS. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/94-sensor-s3-e2e-automatic-object-verification.png) |
| [95](#evidence-95) | Dữ liệu tải từ S3, GZIP, SHA-256, checksum và 12/12 validation toàn vẹn PASS. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/95-sensor-s3-e2e-data-integrity-verification.png) |
| [96](#evidence-96) | Đối chiếu đủ 4 alert giữa Sensor, CloudWatch và S3; 3 Flow ID test và alert bổ sung đều khớp. | [PNG](../../evidence/week-03/s3-log-storage/screenshots/96-sensor-s3-e2e-three-way-verification.png) |

> **Lưu ý về đường dẫn:** Danh sách ảnh dựa trên kết quả liệt kê Windows do sinh viên cung cấp. Ảnh 26 được tham chiếu bằng tên PNG đã chuẩn hóa theo bước xử lý tên file; nếu máy vẫn giữ tên cũ `26-sensor-s3-upload-script-dry-run.webp.png` hoặc ảnh là WebP với đuôi khác, chỉnh đúng đường dẫn Markdown. Các file ảnh còn lại dùng tên PNG từ danh sách repository, không dùng tên preview WebP trong Library. Tài liệu này sử dụng liên kết tương đối, không nhúng Base64, vì hình gốc đã có trong repository. Phải đặt đúng tại `docs/week-03/s3-log-storage.md` để đường dẫn hiển thị đúng trên GitHub hoặc Markdown Preview. Chưa mở trực tiếp cả 102 file trên ổ D: để kiểm tra khả năng render từng ảnh.

> **Bảo mật minh chứng:** Các ảnh Console/Session Manager có thể chứa email sinh viên, Session ID và định danh tài nguyên. Trước khi chia sẻ GitHub công khai, cần kiểm tra, che thông tin cá nhân hoặc thông tin nhạy cảm trên bản ảnh chia sẻ (giữ bản gốc riêng nếu cần nộp giảng viên). Tuyệt đối không commit access key, secret key, session token hay file credential. Nội dung report sử dụng các thông tin định danh tài nguyên cần thiết để giải thích bài lab; cân nhắc ẩn nếu repository công khai.

## 10. Kết luận

Hạng mục 5 – S3 Log Storage đã hoàn thành phần triển khai và kiểm thử kỹ thuật trong AWS Learner Lab. Hệ thống sử dụng S3 Bucket đã có, IAM instance role, SSE-S3, versioning và cấu trúc Object Key theo Sensor, ngày, cửa sổ UTC, SHA-256. Python uploader lọc alert, nén GZIP, xác minh checksum và metadata; bộ dữ liệu lịch sử 74 alert được upload thử nghiệm và phục hồi đúng dữ liệu gốc.

Scheduler quản lý các window 5 phút bằng checkpoint, snapshot, grace period, file lock và retry. Sau khi triển khai Systemd Service và Timer, hệ thống tự động xử lý backlog, tiếp tục hoạt động sau reboot và không yêu cầu sinh viên gọi uploader thủ công ở lần E2E cuối. Trong window 00:25–00:30 UTC ngày 24/12/2026, Timer chạy lúc 00:35, lưu đủ 4 alert (ba alert kiểm thử SID 2100498 và một alert bổ sung SID 2210044), giảm kích thước từ 3.617 xuống 717 bytes (80,18%). Checkpoint tiến đúng, pending directory trống. Dữ liệu giải nén từ S3 giống từng byte với dữ liệu local; cả Sensor, CloudWatch và S3 có đủ bốn danh tính alert khớp nhau. Các validation 8/8 Object Metadata, 12/12 Data Integrity và kiểm thử three-way đều PASS.

Các kết quả này đáp ứng mục tiêu lưu trữ tự động và xác minh dữ liệu trong phạm vi bài lab, là nền tảng cho các bước IaC, giám sát và hoàn thiện báo cáo. Các giới hạn về rotation, late event, khả năng thu thập khi downtime, idempotency phân tán, hiệu năng và chi phí cần tiếp tục nghiên cứu trước khi coi hệ thống là giải pháp production hoàn chỉnh.

### Ghi nhận sử dụng AI

ChatGPT hỗ trợ giải thích thiết kế, gợi ý lệnh, xây dựng script, xử lý lỗi, tổng hợp các kết quả thực nghiệm và soạn thảo Markdown từ quá trình sinh viên thực hiện. Các số đo, kết quả PASS, hash, timestamps, Flow ID và danh sách ảnh được lấy từ thao tác thực tế do sinh viên thực hiện trong AWS Learner Lab. Sinh viên cần kiểm tra lại nội dung, đường dẫn ảnh và các file triển khai, bảo đảm có thể giải thích kiến trúc, cơ chế checkpoint, conditional write và kết quả thực nghiệm khi báo cáo.
