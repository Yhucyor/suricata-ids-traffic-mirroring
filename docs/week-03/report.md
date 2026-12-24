# Báo cáo Tuần 3 – Tích hợp, bảo mật, giám sát và tự động hóa Suricata IDS

**Đề tài:** A Suricata Intrusion Detection System with VPC Traffic Mirroring  
**Môn học:** Cloud Computing đợt 2 – HK1 2026–2027  
**GVHD:** Huỳnh Xuân Phụng  
**Sinh viên:** Nguyễn Trọng Thức – 24110349  
**Vai trò:** Trưởng nhóm  
**Ngày kiểm thử:** 23–24/12/2026 (UTC)  
**GitHub:** [Suricata IDS với VPC Traffic Mirroring](https://github.com/Yhucyor/suricata-ids-traffic-mirroring)

**Trạng thái:** Đã hoàn thành các mục tiêu kỹ thuật chính của Tuần 3: cải thiện đường Traffic Mirroring, kiểm thử phục hồi Sensor, tích hợp CloudWatch Logs, lưu trữ và tự động hóa Amazon S3, kiểm thử End-to-End. Đã xác nhận 8 commit Week 3 trên main; 5 commit đã có trên origin/main tại lần kiểm tra, 3 commit mới đang ở local. Cần commit/push báo cáo và README, bổ sung worklog thực tế, kiểm chứng IaC và ghi nhận trạng thái tài nguyên cuối phiên lab.

## 1. Mục tiêu Tuần 3

- Rà soát các tài nguyên AWS, cấu hình mạng và tình trạng dịch vụ đã triển khai ở Tuần 1–2.
- Phân tích hiện tượng TCP packet reordering, so sánh phương án NLB với Direct ENI và kiểm tra lại khả năng phát hiện cảnh báo.
- Kiểm thử khả năng tự phục hồi của Suricata, Unix socket và Health Check sau khi EC2 Sensor reboot.
- Tích hợp CloudWatch Agent để chuyển cảnh báo từ EVE JSON lên CloudWatch Logs, phân quyền đọc log và lọc alert-only.
- Phân tích cảnh báo bằng CloudWatch Logs Insights; đánh giá số lượng sự kiện và độ trễ tiếp nhận log trước/sau reboot.
- Tích hợp lưu trữ log cảnh báo trên Amazon S3; kiểm tra mã hóa, versioning, checksum, nén GZIP và tính toàn vẹn dữ liệu.
- Xây dựng uploader và scheduler Python, tự động chạy bằng systemd timer, kiểm thử checkpoint, xử lý lỗi, retry và chống ghi trùng.
- Kiểm thử End-to-End từ Client đến Web, Sensor, CloudWatch Logs và S3; quản lý mã nguồn, tài liệu, IaC và minh chứng bằng GitHub.

## 2. Kế hoạch thực hiện

| Hạng mục | Công việc dự kiến | Kết quả cần kiểm tra | Giờ dự kiến |
|---|---|---|---:|
| 1. Rà soát hạ tầng | Kiểm tra VPC, EC2, NLB, mirror session, IAM, CloudWatch và S3. | Hạ tầng và dịch vụ sẵn sàng. | 0,5 |
| 2. Packet reordering | So sánh NLB và Direct ENI; kiểm thử tập flow mở rộng. | Xác định phương án mirror phù hợp. | 1,5 |
| 3. Sensor reboot | Kiểm tra boot ID, socket, ruleset, health và traffic sau reboot. | Dịch vụ tự phục hồi và phát hiện alert. | 1,0 |
| 4. CloudWatch Integration | Cài Agent, cấu hình ACL, lọc alert, Logs Insights và thử trước/sau reboot. | Cảnh báo trên Sensor và CloudWatch khớp nhau. | 1,5 |
| 5. S3 Log Storage | Export, nén, upload, kiểm tra metadata, checksum và restore. | Dữ liệu lưu trữ đúng và có tính toàn vẹn. | 1,0 |
| 6. S3 Automation | Scheduler, checkpoint, retry, locking, service/timer và reboot. | Tự động xử lý các window đủ điều kiện. | 1,5 |
| 7. E2E, IaC và tổng hợp | So sánh ba nguồn, quản lý mã nguồn, tài liệu và ghi nhận phần IaC còn thiếu. | Kết quả, commit và báo cáo có thể đối chiếu. | 1,0 |
| | **Tổng thời lượng dự kiến** | | **8,0** |

Thời lượng trên là kế hoạch phân bổ tối thiểu, không phải giờ công thực tế. Các phép thử được thực hiện trong AWS Academy Learner Lab, Region `us-east-1`; thời gian trong kết quả thực nghiệm sử dụng UTC.

## 3. Công việc đã thực hiện

### 3.1. Rà soát hạ tầng AWS

Kiểm tra cấu hình kế thừa từ Tuần 1–2, bao gồm VPC, subnet, Security Group, NLB, Traffic Mirroring, EC2 Sensor và tài nguyên phục vụ giám sát/lưu trữ.

| Thành phần | Thông tin |
|---|---|
| Region / Availability Zone | us-east-1 / us-east-1a |
| VPC | suricata-vpc – 10.20.0.0/16 |
| Application subnet | suricata-app-subnet – 10.20.1.0/24 |
| Monitoring subnet | suricata-monitor-subnet – 10.20.2.0/24 |
| IAM | LabRole / LabInstanceProfile |
| CloudWatch Log Group | /aws/lab/suricata-ids/alerts |
| S3 Bucket | suricata-evidence-24110349 |

| EC2 | Instance type | Hệ điều hành | Private IP |
|---|---|---|---|
| suricata-client | t3.micro | Amazon Linux 2023 | 10.20.1.10 |
| suricata-web | m5.large | Amazon Linux 2023 | 10.20.1.20 |
| suricata-sensor | t3.large | Ubuntu 24.04.5 LTS | 10.20.2.20 |

Kiểm tra NLB nội bộ, UDP listener 4789, trạng thái target, mirror source ENI của Web, mirror filter HTTP hai chiều, mirror target và mirror session. Xác minh Suricata, dịch vụ Health Check và tài nguyên đích CloudWatch/S3. NLB healthy chỉ phản ánh health check, không chứng minh gói mirror đến đúng thứ tự.

**Minh chứng:** [Rà soát hạ tầng](../../evidence/week-03/infrastructure-review/)  
**Commit:** [66f9c8b](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/66f9c8b) – docs(week3): complete infrastructure review and service validation.

### 3.2. Phân tích Packet Reordering và chuyển sang Direct ENI

Ở Tuần 2, một số phiên HTTP trả HTTP 200 nhưng cảnh báo SID 2100498 không xuất hiện ngay. Quan sát packet capture cho thấy có trường hợp FIN đến trước SYN tại Sensor. Tuần 3 tiến hành kiểm thử lại để so sánh đường NLB với Direct ENI.

**Phương pháp thực hiện**

- Gửi request đến Web trong lab, sử dụng marker và client port để phân biệt các flow.
- Bắt gói VXLAN trên interface ens5, phân tích inner TCP, đối chiếu SYN, FIN, sequence/ack và HTTP payload.
- Kiểm tra HTTP event và alert trong eve.json theo thời gian và flow ID.
- Tạo mirror target trực tiếp tới ENI Sensor, điều chỉnh Security Group và mirror session; giữ nguyên luồng HTTP ứng dụng.
- Kiểm thử lại 10 flow với Direct ENI, sau đó mở rộng 30 flow.

| Phương án | Flow quan sát reordering | Tổng flow | Tỷ lệ quan sát |
|---|---:|---:|---:|
| NLB baseline | 7 | 10 | 70% |
| Direct ENI baseline | 1 | 10 | 10% |
| Direct ENI mở rộng | 0 | 30 | 0% |

Kết quả baseline giảm 60 điểm phần trăm số flow có dấu hiệu đảo thứ tự. Trong phép thử mở rộng, không quan sát reordering ở 30 flow. Đây không phải tỷ lệ packet loss hoặc tỷ lệ phát hiện tấn công. Mẫu thử còn nhỏ nên không thể khẳng định Direct ENI luôn loại bỏ reordering hoặc NLB là nguyên nhân duy nhất.

**Kiến trúc sau thay đổi**

- Client ↔ Web: HTTP TCP 80, sử dụng IP riêng.
- Web ENI → Sensor ENI: Traffic Mirroring trực tiếp qua VXLAN UDP 4789.
- Sensor: Suricata 8.0.9, AF_PACKET, interface ens5; ghi log local.
- Health Check: TCP 8081, đường dẫn /health.
- Sensor → CloudWatch Logs và S3: HTTPS TCP 443 qua hai pipeline độc lập.

NLB không còn nằm trong đường mirror được sử dụng cho các phép thử cuối. Chưa có bằng chứng xác nhận NLB cũ đã được xóa.

**Tài liệu:** [Packet Reordering](packet-reordering.md) · [Kiến trúc](architecture.md)  
**Minh chứng:** [Packet Reordering](../../evidence/week-03/packet-reordering/)  
**Commit:** [fd47221](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/fd47221) – fix(week3): mitigate TCP packet reordering using direct ENI mirroring.

### 3.3. Kiểm thử phục hồi Sensor sau reboot

Tiếp tục xác minh bản sửa Unix socket ở Tuần 2 bằng một lần reboot EC2 độc lập, thay vì chỉ restart dịch vụ.

Thư mục /run là runtime directory và nội dung bị mất khi hệ điều hành khởi động lại. Cấu hình systemd drop-in quản lý thư mục runtime của Suricata nhằm bảo đảm socket được tạo lại đúng quyền khi khởi động.

**Các bước kiểm tra**

- Ghi nhận boot ID, uptime và trạng thái dịch vụ trước reboot.
- Reboot EC2 Sensor, kết nối lại bằng Session Manager và đối chiếu boot ID mới.
- Kiểm tra trạng thái suricata.service, suricata-health.service và Unix socket.
- Truy vấn Suricata qua suricatasc, kiểm tra interface, ruleset và log.
- Gửi lưu lượng HTTP mô phỏng, đối chiếu packet capture và alert local.

| Nội dung | Kết quả |
|---|---|
| Boot ID và uptime | Xác nhận hệ điều hành đã reboot |
| Suricata / Health Check | Tự khởi động lại |
| Unix socket | Được tạo lại, có thể truy vấn |
| Health endpoint | HTTP 200, healthy, suricata active |
| Capture | Tiếp tục nhận gói qua Direct ENI |
| Phát hiện cảnh báo | Tiếp tục ghi nhận alert trong phép thử nội bộ |

Ở lần kiểm tra sau reboot trong hạng mục CloudWatch, Suricata ghi nhận 53.766 rules loaded, 0 failed, 0 skipped. Kết quả chứng minh khả năng phục hồi trong các lần reboot đã kiểm thử, không chứng minh Sensor thu nhận mọi packet trong thời gian dừng.

**Mã nguồn:** [Sensor](../../sensor/)  
**Tài liệu:** [Sensor Reboot Validation](sensor-reboot-validation.md)  
**Minh chứng:** [Sensor Reboot](../../evidence/week-03/sensor-reboot-validation/)  
**Commit:** [0c546bc](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/0c546bc) – test(week3): verify Suricata socket recovery after independent EC2 reboot.

### 3.4. Tích hợp CloudWatch Logs

#### Cài đặt và phân quyền CloudWatch Agent

Kiểm tra IAM instance profile, khả năng kết nối endpoint và log group; cài Amazon CloudWatch Agent trên Sensor. Agent đọc file /var/log/suricata/eve.json và chỉ chuyển tiếp bản ghi có event_type là alert.

Ban đầu user cwagent không đủ quyền truy cập thư mục log của Suricata. Sử dụng ACL để cấp quyền đọc file và traverse thư mục, giữ nguyên quyền sở hữu Suricata, không dùng chmod 777 hoặc chuyển Agent sang root.

```bash
sudo setfacl -m u:cwagent:rx /var/log/suricata
sudo setfacl -m u:cwagent:r-- /var/log/suricata/eve.json
sudo -u cwagent test -r /var/log/suricata/eve.json
```

| Thông số | Cấu hình |
|---|---|
| CloudWatch Agent | 1.300075.0b2061 |
| Runtime user | cwagent |
| Source | /var/log/suricata/eve.json |
| Log Group | /aws/lab/suricata-ids/alerts |
| Log Stream | suricata-sensor-i-0818a0f51591b1f47 |
| Retention | 60 ngày tại thời điểm kiểm tra |
| Flush interval | 5 giây |
| Timestamp format | %Y-%m-%dT%H:%M:%S.%f%z |
| Filter | Chỉ event_type = alert |

Cấu hình Agent được lưu trong repository và đối chiếu SHA-256 với file trên Sensor. Nạp cấu hình, xác nhận Agent running và kiểm tra cloud log stream bằng CLI/Console.

#### Kiểm thử End-to-End trước reboot

Sử dụng kịch bản HTTP trong lab: Negative Test truy cập /normal.txt; Positive Test truy cập /positive.txt trả chuỗi mô phỏng `uid=0(root)`. Đây là nội dung tĩnh để kích hoạt signature, không phải khai thác lỗ hổng.

| Bài kiểm thử | Kết quả HTTP | SID 2100498 tại Sensor | SID 2100498 tại CloudWatch |
|---|---|---:|---:|
| Negative | 200 | 0 | 0 |
| Positive 1 | 200 | 1 | 1 |
| Positive 2 | 200 | 1 | 1 |
| Positive 3 | 200 | 1 | 1 |

Ba Positive Test khớp flow ID giữa local và CloudWatch. Negative không phát sinh SID mục tiêu tại lần đo nhưng chưa xác minh được HTTP event tương ứng ở local; điều này được kiểm thử lại sau reboot.

#### Phân tích CloudWatch Logs Insights

Dùng Logs Insights để lọc theo SID, flow ID và time range, thống kê chữ ký cảnh báo và độ trễ ingestion. Ví dụ truy vấn thống kê:

```sql
fields alert.signature_id, alert.signature
| filter event_type = "alert"
| stats count(*) as alert_count by alert.signature_id, alert.signature
| sort alert_count desc
```

Đối chiếu lịch sử từ 17/12/2026 00:00 đến trước 23/12/2026 15:20 UTC:

| Event type | Sensor (local) | CloudWatch |
|---|---:|---:|
| stats | 4.285 | 0 |
| flow | 148 | 0 |
| alert | 74 | 74 |
| http | 62 | 0 |
| fileinfo | 62 | 0 |
| anomaly | 1 | 0 |
| **Tổng cộng** | **4.632** | **74** |

Số bản ghi không cần gửi = 4.632 − 74 = 4.558. Tỷ lệ giảm số bản ghi chuyển tiếp = 4.558 / 4.632 × 100 = **98,40%**. Đây là mức giảm số lượng event trong mẫu đã đối chiếu, không phải tỷ lệ giảm chi phí AWS hoặc dung lượng.

| SID | Sensor | CloudWatch |
|---|---:|---:|
| 2100498 | 61 | 61 |
| 2210010 | 6 | 6 |
| 2210044 | 5 | 5 |
| 2221010 | 1 | 1 |
| 2002825 | 1 | 1 |
| **Tổng** | **74** | **74** |

Số lượng theo SID khớp trong phạm vi lịch sử. Các alert này không đại diện cho số vụ tấn công thực tế.

#### Kiểm thử CloudWatch sau reboot

Reboot Sensor, xác nhận Agent, Suricata, Health Check tự chạy; kiểm tra ACL và hash cấu hình còn đúng. Thực hiện lại Negative và 3 Positive Test:

| Test | Flow ID | HTTP event | Sensor SID 2100498 | CloudWatch SID 2100498 |
|---|---|---|---:|---:|
| Negative | 513446587155817 | 200 | 0 | 0 |
| Positive 1 | 440031992968096 | 200 | 1 | 1 |
| Positive 2 | 1035050856206670 | 200 | 1 | 1 |
| Positive 3 | 1631212399555847 | 200 | 1 | 1 |

Cả bốn trường hợp đáp ứng kết quả mong đợi đối với SID kiểm thử. Log lịch sử vẫn truy vấn được sau reboot.

Độ trễ ingestion = @ingestionTime − @timestamp, tính bằng millisecond:

| Mẫu Positive | Trước reboot (ms) | Sau reboot (ms) |
|---|---:|---:|
| 1 | 5.168 | 5.140 |
| 2 | 3.156 | 3.132 |
| 3 | 1.151 | 1.125 |
| **Trung bình** | **3.158,33** | **3.132,33** |

Độ trễ trung bình giảm 26 ms (xấp xỉ 0,82%). Hai nhóm chỉ có ba mẫu mỗi nhóm nên chưa đủ để kết luận reboot cải thiện hiệu năng. Kết quả cho thấy độ trễ quan sát tương đối ổn định.

**Mã nguồn:** [CloudWatch Agent config](../../sensor/cloudwatch-agent-config.json) · [Kịch bản E2E](../../tests/cloudwatch-e2e-test.sh) · [Logs Insights](../../scripts/cloudwatch-logs-insights-queries.txt)  
**Tài liệu:** [CloudWatch Integration](cloudwatch-integration.md) · [CloudWatch Logs](cloudwatch-logs.md)  
**Minh chứng:** [CloudWatch Integration](../../evidence/week-03/cloudwatch-integration/) · [Kết quả E2E](../../evidence/week-03/cloudwatch-integration/logs/e2e-results.csv) · [Ingestion delay](../../evidence/week-03/cloudwatch-integration/logs/ingestion-delay.csv) · [Event statistics](../../evidence/week-03/cloudwatch-integration/logs/event-statistics.csv)  
**Commit:** [c468ea6](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/c468ea6) – feat(week3): integrate Suricata alerts with CloudWatch Logs; [9591969](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/9591969) – docs(week3): add CloudWatch Logs Insights query library.

### 3.5. Tích hợp lưu trữ log trên Amazon S3

#### Kiểm tra bucket và quyền truy cập

Sử dụng bucket suricata-evidence-24110349 tại us-east-1; xác minh quyền truy cập bằng LabInstanceProfile và SDK, không lưu access key trong mã nguồn.

| Thuộc tính | Kết quả |
|---|---|
| Bucket Versioning | Enabled |
| Default Encryption | SSE-S3 (AES256) |
| Block Public Access | Bật |
| Định dạng lưu trữ | JSON Lines nén GZIP (.jsonl.gz) |
| Prefix production | suricata/alerts/ |
| Nhận dạng object | Sensor ID, ngày UTC, window, SHA-256 |
| Metadata | Sensor ID, loại event, số alert, khoảng thời gian, hash |

Versioning hỗ trợ quản lý phiên bản object, không đồng nghĩa với Object Lock hoặc bảo đảm bất biến. SSE-S3 bảo vệ dữ liệu lưu trữ; SHA-256 và checksum được sử dụng để kiểm tra tính toàn vẹn.

#### Export, nén và upload thủ công

- Trích xuất các event alert từ EVE JSON vào JSONL, loại bỏ event không thuộc phạm vi lưu trữ.
- Nén GZIP, tính SHA-256 của dữ liệu gốc và dữ liệu nén.
- Upload object lên S3, kiểm tra metadata, mã hóa, version ID và checksum.
- Tải lại object, giải nén và so sánh số lượng bản ghi, chữ ký cảnh báo và hash.

| Phép thử | Alert | Kích thước gốc (byte) | Kích thước nén (byte) | Giảm dung lượng |
|---|---:|---:|---:|---:|
| Upload thủ công | 74 | 67.577 | 4.367 | 93,54% |
| Python uploader | 74 | 67.577 | 4.113 | 93,91% |

Hai kết quả nén là từ hai lần thực hiện. Không coi 74 alert ở hai phép thử là 148 cảnh báo độc lập.

#### Xây dựng Python uploader

File upload-alerts-to-s3.py được chuẩn bị trên Windows, kiểm tra và triển khai lên Sensor. Script thực hiện lọc alert theo cửa sổ thời gian, thống kê theo SID, nén GZIP, xác minh integrity, tạo object key xác định theo hash và gửi lên S3 bằng Boto3.

Các tình huống đã kiểm thử:

- Dry-run: lập kế hoạch, trích xuất và tính hash nhưng không upload.
- Production upload: ghi object và xác minh thuộc tính object.
- Upload lặp lại: kiểm tra object đã tồn tại, tránh tạo bản ghi lưu trữ trùng.
- Không có alert: SKIP, không tạo object rỗng.
- Tải lại: giải nén và đối chiếu dữ liệu với nguồn local.

**Mã nguồn:** [S3 uploader](../../scripts/upload-alerts-to-s3.py)  
**Tài liệu và minh chứng:** [S3 Log Storage](s3-log-storage.md) · [S3 evidence](../../evidence/week-03/s3-log-storage/)  
**Commit:** [89f0d6f](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/89f0d6f) – feat(week3): implement automated Suricata alert storage on Amazon S3 (đã commit local tại lần kiểm tra).

### 3.6. Tự động hóa S3 bằng Scheduler và systemd

#### Chuẩn bị môi trường Python và checkpoint

Sensor sử dụng Python 3.12.3 cùng môi trường ảo /opt/suricata/s3-venv/ (Boto3/Botocore 1.45.7) để tách SDK của uploader khỏi Python hệ thống.

| Tham số | Giá trị |
|---|---|
| Source | /var/log/suricata/eve.json |
| State | /var/lib/suricata-s3-upload/checkpoint.json |
| Pending snapshot | /var/lib/suricata-s3-upload/pending/ |
| Window | 300 giây (5 phút) |
| Grace | 120 giây (2 phút) |
| Số window tối đa mỗi lượt | 12 |
| Quyền checkpoint | root:root, 600 |
| Quyền thư mục pending | root:root, 700 |

Checkpoint lưu mốc next_start, thông tin Sensor, nguồn log, inode/device, window, grace và lần xử lý thành công gần nhất. Scheduler chọn các cửa sổ đủ điều kiện từ checkpoint đến eligible end, theo mốc thời gian UTC.

Công thức: eligible end = floor((current time − grace) / window) × window. Một window xử lý dữ liệu từ start (bao gồm) đến end (không bao gồm). Grace giúp tránh xử lý cửa sổ vừa kết thúc quá sớm, nhưng không bảo đảm thu đủ mọi event đến trễ.

#### Kiểm thử chế độ scheduler

- Dry-run một window và batch: kiểm tra time window, số lượng pending, không tải S3 và không thay đổi checkpoint.
- Production: tạo snapshot alert, gọi uploader, xác minh kết quả rồi mới tiến checkpoint và xóa snapshot đã xử lý.
- Window không có alert: không tạo S3 object, vẫn tiến checkpoint khi xử lý thành công.
- Window có alert: lưu object JSONL.GZIP, kiểm tra checksum và metadata.

Trong 13 window từ 15:20 đến 16:25 UTC ngày 23/12, 12 window không có alert và window 16:20–16:25 có 3 alert SID 2100498. Tệp 2.813 bytes nén còn 611 bytes (giảm 78,28%). Checkpoint kết thúc ở 16:25 UTC.

#### Kiểm thử xử lý lỗi và đồng nhất dữ liệu

| Kiểm thử | Kết quả |
|---|---|
| Uploader gặp lỗi giả lập | Checkpoint test giữ 16:20; snapshot 3 alert được giữ lại |
| Retry | Dùng lại snapshot; kiểm tra object đã có và tiến checkpoint test đến 16:25 |
| Production idempotency | Checkpoint production và version object không đổi trong phép thử |
| File locking | Process thứ hai SKIP khi lock đang được giữ; có thể chạy sau khi lock được giải phóng |
| Conditional write | Lần ghi đầu HTTP 200, ghi key trùng với điều kiện HTTP 412; 12/12 kiểm tra PASS |

Cơ chế chỉ cập nhật checkpoint sau khi uploader thành công nhằm hỗ trợ khôi phục lỗi. Lock được áp dụng tại Sensor; không khẳng định là distributed lock hoặc exactly-once trong tất cả tình huống crash.

#### Cấu hình systemd service và timer

| Unit | Chức năng |
|---|---|
| suricata-s3-upload.service | Thực thi scheduler theo giới hạn 12 window |
| suricata-s3-upload.timer | Kích hoạt service mỗi 5 phút theo UTC |
| OnCalendar | *-*-* *:00/5:00 UTC |
| AccuracySec | 1s |
| RandomizedDelaySec | 0 |
| Persistent | true |

Kiểm tra syntax và hash file cấu hình trên Windows/Sensor. Chạy service thủ công để kiểm tra lần đầu: xử lý 12 window rỗng, checkpoint từ 16:25 sang 17:25 ngày 23/12. Journal xác nhận scheduler hoàn thành, pending directory rỗng.

Kích hoạt timer vào 23:36 UTC ngày 23/12, xác nhận enabled và active (waiting). Theo dõi các lần chạy tự động:

| Thời điểm chạy UTC | Completed windows | Next checkpoint UTC |
|---|---:|---|
| 23/12 23:40 | 12 | 23/12 18:25 |
| 23/12 23:45 | 12 | 23/12 19:25 |
| 23/12 23:50 | 12 | 23/12 20:25 |

Tại 23:48:14 còn 52 window chưa xử lý (260 phút dữ liệu). Tại 00:11:54 ngày 24/12, checkpoint = eligible end = 00:05 UTC, pending windows = 0. Scheduler đã bắt kịp toàn bộ window đủ điều kiện tại thời điểm đo.

#### Kiểm tra sau khi reboot Sensor

| Mốc | Kết quả |
|---|---|
| Trước reboot (00:13 UTC) | Checkpoint 00:05; timer enabled |
| Sau reboot | Boot ID thay đổi; Suricata, Health Check, CloudWatch Agent và timer active |
| Health endpoint | HTTP 200, healthy |
| Lần chạy 00:15:35 | Tiếp tục từ checkpoint 00:05 đến 00:10 |
| Lần chạy 00:20 | Tiếp tục từ 00:10 đến 00:15 |
| Sau xử lý | Checkpoint giữ quyền 600, pending không còn snapshot |

Không khởi tạo lại checkpoint từ đầu sau reboot. Các lần xử lý tiếp tục đúng mốc đã lưu.

**Mã nguồn:** [Scheduler](../../scripts/scheduled-s3-upload.py) · [Systemd service](../../sensor/systemd/suricata-s3-upload.service) · [Systemd timer](../../sensor/systemd/suricata-s3-upload.timer)  
**Tài liệu và minh chứng:** [S3 Log Storage](s3-log-storage.md) · [S3 evidence](../../evidence/week-03/s3-log-storage/)  
**Commit:** [89f0d6f](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/89f0d6f) – feat(week3): implement automated Suricata alert storage on Amazon S3 (đã commit local tại lần kiểm tra).

### 3.7. Kiểm thử End-to-End tự động toàn hệ thống

Ngày 24/12/2026, kiểm tra cả bốn dịch vụ Suricata, Health Check, CloudWatch Agent và S3 timer đang active. Client thực hiện ba HTTP request đến nội dung Positive Test trong khoảng 00:26:52–00:26:56 UTC, sử dụng Test ID 20261224T002637Z.

| Flow ID | Timestamp UTC | SID |
|---|---|---:|
| 1364709157172457 | 00:26:52.580269 | 2100498 |
| 1691483927668211 | 00:26:54.591127 | 2100498 |
| 41857281236267 | 00:26:56.600293 | 2100498 |

Sensor sinh ba cảnh báo SID 2100498. CloudWatch tìm thấy đủ ba alert, ba flow ID riêng biệt và không thiếu flow ID. Ngoài ra, một alert SID 2210044 (SURICATA STREAM Packet with invalid timestamp) xuất hiện cùng window và được lưu tại cả ba nguồn.

Timer 00:35 UTC tự động xử lý window 00:25–00:30. Lần chạy 00:30 chưa xử lý window này vì grace period. Scheduler tạo snapshot 4 alert, uploader nén và ghi lên S3, nhận HTTP 200 và xác minh thành công object. Sau khi upload, checkpoint tiến đến 00:30 và snapshot được xóa.

| Thông số | Kết quả thực tế |
|---|---|
| Window | 24/12/2026 00:25:00–00:30:00 UTC |
| Scheduler execution | 00:35:00–00:35:02 UTC |
| Tổng alert | 4 (SID 2100498: 3; SID 2210044: 1) |
| Kích thước gốc | 3.617 bytes |
| Kích thước nén | 717 bytes |
| Dung lượng tiết kiệm | 2.900 bytes (80,18%) |
| Tỷ lệ nén | 5,04:1 |
| HTTP status | 200 |
| Content-Type | application/gzip |
| Encryption | AES256 |
| S3 object metadata | 8/8 điều kiện PASS |
| Data integrity | 12/12 điều kiện PASS |

Object key được tạo theo định dạng:

```text
suricata/alerts/sensor=i-0818a0f51591b1f47/year=2026/month=12/day=24/
alerts-20261224T002500Z-20261224T003000Z-f103a0cd21c09e1f05d5757ff7f3f735338508085ca1ba85679060b81d83d7a1.jsonl.gz
```

Hai dòng trên là một object key (xuống dòng để dễ đọc). Tệp S3 được tải lại và giải nén. SHA-256 của dữ liệu nén và dữ liệu gốc, checksum S3, metadata và thống kê cảnh báo đều khớp.

**Kết quả so sánh ba nguồn**

| Nội dung | Sensor | CloudWatch | S3 |
|---|---:|---:|---:|
| Tổng alert trong window | 4 | 4 | 4 |
| SID 2100498 | 3 | 3 | 3 |
| SID 2210044 | 1 | 1 | 1 |
| Flow ID của ba test | Khớp | Khớp | Khớp |
| Danh tính alert trong window | Khớp | Khớp | Khớp |

Dữ liệu local và object S3 sau giải nén giống nhau từng byte. CloudWatch được đối chiếu danh tính alert gồm timestamp, flow ID, SID và số lần xuất hiện, không tuyên bố message giống từng byte. Kết quả chứng minh pipeline tự động hoạt động đầy đủ trong phép thử, không chỉ upload thủ công.

**Tài liệu:** [S3 Log Storage – E2E](s3-log-storage.md)  
**Minh chứng:** [S3 evidence](../../evidence/week-03/s3-log-storage/)  
**Commit:** [89f0d6f](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/89f0d6f) – feat(week3): implement automated Suricata alert storage on Amazon S3 (đã commit local tại lần kiểm tra).

### 3.8. Infrastructure as Code và tổng hợp mã nguồn

Tổ chức cấu hình và mã nguồn theo từng chức năng để có thể truy vết, kiểm tra lại và chuẩn bị tái triển khai.

| Đường dẫn | Nội dung |
|---|---|
| sensor/cloudwatch-agent-config.json | CloudWatch Agent alert-only |
| sensor/health.py, sensor/suricata-health.service | Health Check |
| sensor/runtime-directory.conf | Quản lý thư mục runtime/socket |
| scripts/upload-alerts-to-s3.py | Upload và xác minh object |
| scripts/scheduled-s3-upload.py | Scheduler và checkpoint |
| sensor/systemd/ | Service và timer S3 |
| tests/ | Công cụ kiểm thử HTTP và CloudWatch |
| iac/template.yaml | Template CloudFormation cần kiểm chứng |
| docs/week-03/ | Tài liệu chi tiết và báo cáo |
| evidence/week-03/ | Minh chứng bằng log và ảnh trên repository |

Kiểm tra SHA-256 của các file S3 trên Windows và cấu hình triển khai tương ứng; giữ checkpoint, credential và runtime snapshot ngoài mã nguồn. IaC cần phân biệt tự động hóa cấu hình dịch vụ bằng script/systemd với tự động hóa cấp phát tài nguyên AWS bằng CloudFormation.

Template và tài liệu IaC đã được đưa vào đợt commit IaC theo lịch sử Git mới. Chưa có minh chứng xác nhận validate-template, stack events hoặc deploy stack; commit mã nguồn không thay thế kết quả triển khai AWS. Do đó không đánh dấu IaC CloudFormation hoàn thành. Các hướng dẫn triển khai lại, tham số, mapping tài nguyên và kiểm soát thay đổi được mô tả trong tài liệu IaC để tiếp tục ở Tuần 4.

**Tài liệu:** [Infrastructure as Code](infrastructure-as-code.md) · [Troubleshooting](troubleshooting.md)
**Commit:** [3783519](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/3783519) – docs(week3): document infrastructure as code and deployment configuration; [888b0a7](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/888b0a7) – docs(week3): finalize architecture monitoring and troubleshooting documentation.

### 3.9. Tổng hợp commit và kết thúc phiên lab

Theo kết quả git --no-pager log -8 --oneline ngày 24/12/2026, HEAD → main ở 888b0a7, origin/main ở 9591969. Tại lần kiểm tra này, 8 commit Week 3 đã được xác nhận, trong đó 3 commit mới chưa push lên remote.

| Hạng mục | Commit | Commit message | Trạng thái tại lần kiểm tra |
|---|---|---|---|
| Rà soát hạ tầng | [66f9c8b](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/66f9c8b) | docs(week3): complete infrastructure review and service validation | origin/main |
| Packet reordering | [fd47221](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/fd47221) | fix(week3): mitigate TCP packet reordering using direct ENI mirroring | origin/main |
| Sensor reboot | [0c546bc](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/0c546bc) | test(week3): verify Suricata socket recovery after independent EC2 reboot | origin/main |
| CloudWatch Integration | [c468ea6](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/c468ea6) | feat(week3): integrate Suricata alerts with CloudWatch Logs | origin/main |
| CloudWatch Logs Insights | [9591969](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/9591969) | docs(week3): add CloudWatch Logs Insights query library | origin/main |
| S3 Log Storage & Automation | [89f0d6f](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/89f0d6f) | feat(week3): implement automated Suricata alert storage on Amazon S3 | main (local) |
| Infrastructure as Code | [3783519](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/3783519) | docs(week3): document infrastructure as code and deployment configuration | main (local) |
| Tài liệu chuyên đề | [888b0a7](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/888b0a7) | docs(week3): finalize architecture monitoring and troubleshooting documentation | main (local) |

Các đường dẫn của commit local sẽ truy cập được trên GitHub sau khi push thành công. Báo cáo không tự ghi mã commit của chính nó trước khi commit. Không coi hash SHA-256 của file là hash commit Git.

- [x] Hoàn thành tích hợp, kiểm thử kỹ thuật và tổng hợp kết quả.
- [x] Lưu mã nguồn, cấu hình và minh chứng theo từng hạng mục.
- [x] Soạn tài liệu chuyên đề và báo cáo Tuần 3.
- [x] Xác nhận commit local S3, IaC, tài liệu chuyên đề và cập nhật bảng commit.
- [ ] Commit báo cáo và README; push các commit mới, xác nhận main đồng bộ origin/main.
- [ ] Xác minh CloudFormation và bổ sung worklog giờ thực tế.
- [ ] Ghi nhận trạng thái dừng/xóa tài nguyên theo quy định Learner Lab.

## 4. Kết quả đạt được

| Hạng mục | Kết quả | Trạng thái |
|---|---|---|
| Infrastructure Review | Xác minh VPC, EC2, NLB, mirror, IAM và dịch vụ | Hoàn thành |
| Packet Reordering | NLB 7/10; Direct ENI 1/10; mở rộng 0/30 | Hoàn thành kiểm thử |
| Sensor Reboot | Dịch vụ, Unix socket, health và capture phục hồi | Thành công |
| CloudWatch Logs | 74/74 alert lịch sử, giảm 98,40% số event chuyển tiếp | Thành công |
| CloudWatch E2E sau reboot | 4/4 trường hợp đúng kỳ vọng SID mục tiêu | Thành công |
| Ingestion delay | Trung bình 3.158,33 ms trước và 3.132,33 ms sau reboot | Đã đo |
| S3 Log Storage | GZIP, SSE-S3, versioning, checksum, restore | Thành công |
| S3 Scheduler | Checkpoint, retry, locking, conditional write | Thành công trong phép thử |
| Systemd timer | 5 phút, tự chạy, backlog 0 tại mốc đo | Thành công |
| Pipeline sau reboot | Checkpoint tiếp tục, timer tự khởi động | Thành công |
| E2E ba nguồn | 4/4 alert khớp, 3.617 → 717 bytes | Thành công |
| Integrity S3 | 12/12 điều kiện PASS; local và S3 giống từng byte | Thành công |
| CloudFormation IaC | Thiết kế và tài liệu, chưa xác minh stack | Chưa hoàn thành triển khai |
| Git/GitHub | 8 commit Week 3 xác nhận; 3 commit mới local tại lần kiểm tra | Chờ commit báo cáo và push |
| Worklog và cleanup | Chưa xác nhận giờ thực tế và trạng thái tài nguyên cuối phiên | Chờ hoàn tất |

Hệ thống đã hoàn thành mục tiêu chức năng chính của Tuần 3. So với Tuần 2, đường mirror trực tiếp đã được thử nghiệm, khả năng tự phục hồi được kiểm chứng, log cảnh báo có thể giám sát tập trung và lưu trữ tự động với kiểm tra tính toàn vẹn.

## 5. Khó khăn và cách xử lý

| Vấn đề | Cách xử lý | Kết quả |
|---|---|---|
| Gói TCP đến sai thứ tự qua NLB trong một số flow | Phân tích capture; chuyển mirror target sang Direct ENI; chạy lại bài thử baseline và mở rộng. | Tỷ lệ quan sát giảm từ 7/10 còn 1/10, không thấy trong tập 30 flow. |
| Unix socket có thể mất sau reboot | Quản lý runtime directory bằng systemd drop-in và kiểm thử reboot độc lập. | Socket được tạo lại, truy vấn dịch vụ và capture thành công. |
| cwagent không đọc được EVE JSON | Cấp quyền ACL đọc file và truy cập thư mục. | Agent đọc log với quyền hạn chế, không thay quyền sở hữu. |
| EVE JSON chứa nhiều event không cần gửi đi | Lọc event_type = alert trong cấu hình Agent. | 74/4.632 event được gửi trong phạm vi đo. |
| Cần phân biệt HTTP bình thường và nội dung khớp signature | Đối chiếu marker, flow ID, HTTP event và SID. | Sau reboot, Negative và 3 Positive đúng kết quả mong đợi. |
| Phải kiểm tra toàn vẹn log khi lưu S3 | Nén GZIP, SHA-256, metadata, checksum và tải lại đối chiếu. | File restore giống local từng byte trong phép thử cuối. |
| SDK cũ hoặc khác môi trường triển khai | Dùng Python venv riêng và xác minh SDK. | Uploader/scheduler chạy bằng môi trường xác định. |
| Window không có alert | Cho phép SKIP upload nhưng cập nhật checkpoint khi xử lý thành công. | Không tạo object rỗng; scheduler tiến tiếp. |
| Upload lỗi hoặc ghi trùng | Giữ snapshot/checkpoint khi lỗi, khóa tiến trình, conditional write và retry. | Kiểm thử lỗi, retry và ghi có điều kiện thành công. |
| Backlog nhiều window | Giới hạn 12 window/lượt, chạy timer 5 phút, theo dõi pending. | Pending về 0 tại thời điểm đo. |
| Kiểm tra journal trước lịch chạy | Đối chiếu thời gian UTC và Next Trigger, kiểm tra sau 00:35. | Nhận đủ journal upload tự động. |
| Checkpoint sau reboot | Lưu state trên đĩa, bật timer tự khởi động; đối chiếu boot ID và mốc xử lý. | Tiếp tục xử lý từ checkpoint trước đó. |
| IaC chưa có evidence triển khai | Phân biệt script automation với CloudFormation và ghi rõ bước còn thiếu. | Không báo cáo nhầm IaC đã deploy. |

**Giới hạn:** Các phép đo thực hiện trong lab với số lượng flow nhỏ. Chưa kiểm thử tải lớn, nhiều Sensor, HA, log rotation tạo file mới với ACL, event đến trễ ngoài grace hoặc mọi điểm lỗi khi mất điện/kết nối. Không khẳng định có thể thu hồi packet khi Sensor tắt. S3 versioning không đồng nghĩa Object Lock; chưa xác minh lifecycle, chính sách least privilege riêng hoặc CloudWatch Alarm. Chi phí AWS thực tế chưa được tổng hợp.

## 6. Worklog Tuần 3

**Sinh viên:** Nguyễn Trọng Thức – 24110349  
**Vai trò:** Trưởng nhóm

| Hạng mục | Công việc thực hiện | Giờ kế hoạch | Giờ thực tế |
|---|---|---:|---|
| 1 | Rà soát VPC, subnet, EC2, NLB, mirror session, IAM, dịch vụ lưu log. | 0,5 | 1 |
| 2 | Phân tích TCP packet reordering, chuyển Direct ENI, chạy baseline và extended test. | 1,5 | 2 |
| 3 | Reboot EC2 độc lập, kiểm tra runtime socket, health và alert. | 1,0 | 1.5 |
| 4 | Tích hợp CloudWatch Agent, ACL, alert-only, Logs Insights, đo ingestion delay và thử sau reboot. | 1,5 | 1.5 |
| 5 | Export log, nén GZIP, kiểm tra hash, upload S3 và restore. | 1,0 | 1.5 |
| 6 | Scheduler, checkpoint, failure recovery, retry, locking, conditional write, service/timer và reboot. | 1,5 | 2 |
| 7 | Three-way E2E, tổng hợp IaC, tài liệu, commit và báo cáo. | 1,0 | 1 |
| | **Tổng cộng** | **8,0** | **10.5** |

Các cột giờ thực tế điền theo thời gian làm việc thực sự, không lấy giờ kế hoạch làm giờ thực tế. Chi phí cuối đợt sẽ được báo cáo từ AWS Learner Lab.


## 7. Kết luận và công việc Tuần 4

Trong Tuần 3, hệ thống Suricata IDS được cải thiện từ mô hình thử nghiệm chức năng lõi sang pipeline giám sát và lưu trữ cảnh báo tự động. Direct ENI cho kết quả packet ordering tốt hơn trong tập thử; Sensor tự phục hồi sau reboot. CloudWatch Agent chỉ chuyển tiếp alert, hỗ trợ phân tích Logs Insights và giảm số lượng bản ghi không cần lưu tập trung. S3 lưu dữ liệu theo cửa sổ thời gian, nén GZIP, mã hóa và xác minh checksum. Scheduler và timer được kiểm thử về checkpoint, xử lý lỗi và tiếp tục sau reboot.

Kiểm thử cuối ghi nhận đủ 4 alert tại Sensor, CloudWatch và S3, trong đó có 3 alert chủ đích thuộc SID 2100498 và 1 alert bổ sung SID 2210044. Dữ liệu S3 giải nén khớp với local từng byte. Đây là kết quả thực nghiệm trong phạm vi lab, chưa phải đánh giá hiệu năng ở môi trường production.

Tuần 4 dự kiến:

- Kiểm thử tổng thể hệ thống và mở rộng số lượng flow, đánh giá độ ổn định, latency, CPU/RAM và dung lượng log.
- Kiểm tra log rotation, late event, tình huống mất kết nối và phục hồi dài hơn.
- Rà soát Security Group, IAM LabRole, quyền file, bảo mật log và truy cập S3.
- Xác minh CloudFormation template/stack theo quyền cho phép của Learner Lab; không triển khai đè tài nguyên đang chạy.
- Kiểm tra chi phí thực tế, tối ưu tài nguyên và chính sách lưu trữ.
- Hoàn tất Git commit/push, cập nhật báo cáo tổng hợp, worklog và chuẩn bị video demo tối đa 10 phút.
- Dừng hoặc xóa tài nguyên theo hướng dẫn môn học; lưu kết quả cuối và bằng chứng cleanup.
