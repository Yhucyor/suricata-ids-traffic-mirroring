# Week 3 – Troubleshooting và xử lý sự cố hệ thống Suricata IDS trên AWS

- **Môn học:** Cloud Computing đợt 2 – HK1 2026–2027.
- **Nhóm chủ đề:** Security & Compliance.
- **Sinh viên:** Nguyễn Trọng Thức – 24110349.
- **GVHD:** Huỳnh Xuân Phụng.
- **Môi trường:** AWS Learner Lab, Region `us-east-1`.
- **Phạm vi:** Rà soát hạ tầng, Traffic Mirroring, Suricata Sensor, CloudWatch Logs, Amazon S3, systemd và kiểm thử phục hồi.
- **Mốc đối chiếu:** 24/12/2026 (UTC).

> Tài liệu tổng hợp các lỗi và hiện tượng được ghi nhận trong quá trình thực hiện dự án, cách khắc phục đã áp dụng, kết quả kiểm chứng và các bước chẩn đoán đề xuất cho những tình huống có thể phát sinh sau này. Không xem mọi dòng WARNING, SKIP hoặc alert là lỗi hệ thống. Những nguyên nhân chưa được chứng minh hoặc bài kiểm thử chưa thực hiện được ghi rõ. Tất cả các mốc giờ sử dụng UTC, trừ khi ghi khác.

## Mục lục

- [1. Mục tiêu và phương pháp xử lý sự cố](#1-mục-tiêu-và-phương-pháp-xử-lý-sự-cố)
- [2. Kiểm tra nhanh hệ thống](#2-kiểm-tra-nhanh-hệ-thống)
- [3. AWS IAM, credentials và môi trường thực thi](#3-aws-iam-credentials-và-môi-trường-thực-thi)
- [4. VPC Traffic Mirroring và TCP packet reordering](#4-vpc-traffic-mirroring-và-tcp-packet-reordering)
- [5. Suricata Sensor, Unix socket và Health Service](#5-suricata-sensor-unix-socket-và-health-service)
- [6. CloudWatch Agent và CloudWatch Logs](#6-cloudwatch-agent-và-cloudwatch-logs)
- [7. S3 Uploader và kiểm tra object](#7-s3-uploader-và-kiểm-tra-object)
- [8. Scheduler, checkpoint và cơ chế phục hồi](#8-scheduler-checkpoint-và-cơ-chế-phục-hồi)
- [9. systemd Service và Timer](#9-systemd-service-và-timer)
- [10. Kiểm thử End-to-End và đối chiếu kết quả](#10-kiểm-thử-end-to-end-và-đối-chiếu-kết-quả)
- [11. Bảng tổng hợp sự cố và trạng thái](#11-bảng-tổng-hợp-sự-cố-và-trạng-thái)
- [12. Quy trình bảo trì và các vấn đề chưa kiểm chứng](#12-quy-trình-bảo-trì-và-các-vấn-đề-chưa-kiểm-chứng)
- [13. Kết luận](#13-kết-luận)

## 1. Mục tiêu và phương pháp xử lý sự cố

Trong quá trình triển khai IDS thụ động, việc Client nhận HTTP 200 không đồng nghĩa với việc Sensor thu nhận đủ mirrored traffic, và việc Suricata ghi alert không đồng nghĩa cả CloudWatch và S3 đều đã lưu thành công. Vì vậy, chẩn đoán được tiến hành theo từng tầng và theo dõi xuyên suốt nguồn dữ liệu.

```mermaid
flowchart TD
    A["Xác định hiện tượng và thời gian UTC"] --> B["Kiểm tra HTTP Client - Web"]
    B --> C{"Web phản hồi đúng?"}
    C -->|Không| D["Kiểm tra nginx, mạng, SG"]
    C -->|Có| E["Kiểm tra mirrored VXLAN tại Sensor"]
    E --> F{"Có traffic phù hợp?"}
    F -->|Không| G["Kiểm tra source, filter, target, session và SG"]
    F -->|Có| H["Kiểm tra Suricata, EVE JSON, SID và flow"]
    H --> I{"Có alert local?"}
    I -->|Không| J["Kiểm tra rule, stream và packet capture"]
    I -->|Có| K["Đối chiếu CloudWatch và S3 độc lập"]
    K --> L["Kiểm tra Agent / IAM / Timer / Checkpoint / Object"]
    L --> M["Xác minh lại bằng dữ liệu mới và lưu evidence"]
```

### 1.1. Nguyên tắc thực hiện

1. Ghi lại thời gian xảy ra vấn đề, máy đang thao tác, lệnh và exit code.
2. Kiểm tra trạng thái hiện tại trước khi thay cấu hình hoặc restart dịch vụ.
3. Khoanh vùng từng tầng: mạng, capture, detection, log forwarding, storage.
4. Thay đổi một yếu tố tại một thời điểm và có phương án quay lại.
5. So sánh kết quả trước/sau bằng cùng phương pháp hoặc cửa sổ thời gian rõ ràng.
6. Giữ nguyên evidence; không xóa log, pending snapshot hoặc reset checkpoint để làm mất dấu lỗi.
7. Khi thu thập tài liệu công khai, không đưa access key, secret key, session token hoặc nội dung dữ liệu nhạy cảm vào Git.

### 1.2. Phân loại trạng thái

| Trạng thái | Ý nghĩa trong tài liệu |
| --- | --- |
| Đã khắc phục | Có lỗi thực tế và có kết quả xác minh sau sửa |
| Đã giảm thiểu | Chỉ số được cải thiện nhưng nguyên nhân/rủi ro chưa được loại bỏ hoàn toàn |
| Đã kiểm thử | Tình huống giả lập hoặc bài kiểm tra kiểm soát cho kết quả mong đợi |
| Bình thường | Hiện tượng phù hợp thiết kế; không cần khắc phục |
| Chưa xác minh | Chưa đủ bằng chứng về nguyên nhân hoặc khả năng xử lý đầy đủ |
| Đề xuất | Phương án chẩn đoán/bảo trì chưa được thực nghiệm đầy đủ |

## 2. Kiểm tra nhanh hệ thống

### 2.1. Thông tin tham chiếu

| Thành phần | Giá trị |
| --- | --- |
| Client | 10.20.1.10 |
| Web Server | 10.20.1.20, nginx TCP 80 |
| Sensor | 10.20.2.20, Ubuntu 24.04.5 LTS |
| Interface / mirror | ens5 / Direct ENI, VXLAN UDP 4789 |
| Suricata | 8.0.9 |
| Health | http://127.0.0.1:8081/health |
| EVE JSON | /var/log/suricata/eve.json |
| CloudWatch Log Group | /aws/lab/suricata-ids/alerts |
| CloudWatch Log Stream | suricata-sensor-i-0818a0f51591b1f47 |
| S3 bucket | suricata-evidence-24110349 |
| S3 production prefix của lab | suricata/alerts/ |
| Python venv | /opt/suricata/s3-venv/bin/python |
| Checkpoint | /var/lib/suricata-s3-upload/checkpoint.json |
| Pending | /var/lib/suricata-s3-upload/pending/ |

Các giá trị có thể thay đổi khi tạo tài nguyên mới. Kiểm tra lại cấu hình thay vì giả định dùng nguyên ID và IP của lab.

### 2.2. Kiểm tra HTTP, dịch vụ và thời gian

**Trên Client:**

```bash
hostname; date -u
curl -i --max-time 5 http://10.20.1.20/normal.txt
```

**Trên Sensor:**

```bash
hostname; date -u; uptime
systemctl is-active suricata.service suricata-health.service amazon-cloudwatch-agent.service
systemctl is-enabled suricata-s3-upload.timer
systemctl list-timers --all suricata-s3-upload.timer --no-pager
curl -i --max-time 5 http://127.0.0.1:8081/health
sudo stat /var/log/suricata/eve.json
sudo df -h /var/log/suricata /var/lib/suricata-s3-upload
sudo journalctl -b -u suricata-s3-upload.service --no-pager -n 60
sudo cat /var/lib/suricata-s3-upload/checkpoint.json
sudo ls -lah /var/lib/suricata-s3-upload/pending/
```

Đây chủ yếu là các lệnh đọc trạng thái. Nếu kiểm tra SSH/Session Manager, xác minh trước đang ở đúng instance. Curl health cần trả HTTP 200 và trạng thái healthy; service S3 không cần luôn active vì chạy oneshot.

![Trạng thái Sensor trước kiểm thử cuối](../../evidence/week-03/s3-log-storage/screenshots/87-sensor-s3-automatic-e2e-precheck.png)

*Hình 1. Precheck dịch vụ, timer, checkpoint và pending directory trước E2E.*

## 3. AWS IAM, credentials và môi trường thực thi

### 3.1. TR-01 – InvalidClientTokenId hoặc credentials Lab mất hiệu lực

**Hiện tượng thực tế:** Khi rà soát hạ tầng ngày 23/12 trên Windows, lệnh `aws sts get-caller-identity` báo:

```text
InvalidClientTokenId: The security token included in the request is invalid
```

Trong quá trình deploy S3 cũng có lần gặp AccessDenied/explicit deny khi thông tin xác thực của phiên Lab không còn phù hợp. Không suy ra mọi AccessDenied đều do token hết hạn.

**Chẩn đoán:**

```powershell
aws configure list --profile default
aws sts get-caller-identity --profile default
```

Kiểm tra phiên AWS Learner Lab còn hoạt động, profile được sử dụng, Region, credentials tạm thời và thời hạn. Không in secret key hay session token ra log.

**Khắc phục đã thực hiện:** Làm mới phiên Lab hợp lệ, cập nhật đủ credential fields của phiên theo giao diện AWS Academy, rồi thực hiện lại STS. Lần kiểm tra sau hiển thị assumed-role hợp lệ, tiếp tục rà soát VPC, EC2 và các tài nguyên.

**Xác minh:** STS trả identity hợp lệ; thao tác AWS phù hợp với quyền được cấp chạy được. Nếu STS thành công nhưng API vẫn bị deny, kiểm tra action/resource/role thực tế và yêu cầu quyền hợp lệ từ quản trị viên; không sửa policy để né giới hạn Learner Lab.

**Trạng thái:** Đã khắc phục đối với lần token không hợp lệ; quyền AWS Lab có giới hạn.

### 3.2. TR-02 – Không có AWS CLI trên Ubuntu Sensor

**Hiện tượng:** Không thể chạy lệnh AWS CLI trên Sensor ở giai đoạn kiểm tra S3. Đây là thiếu công cụ local, chưa phải kết luận mất quyền S3 hoặc mất mạng.

```bash
command -v aws || echo "AWS CLI is not installed or not in PATH"
command -v python3
sudo /opt/suricata/s3-venv/bin/python -c 'import boto3; print(boto3.__version__)'
```

**Giải pháp đã sử dụng:** AWS CLI trên Windows để quản lý tài nguyên; Python/Boto3 trên Sensor để gọi API, sử dụng IAM instance profile LabRole/LabInstanceProfile. Không cần chép AWS credential từ Windows lên Sensor.

Ví dụ kiểm tra chỉ đọc bằng SDK sau khi venv đã được tạo:

```bash
sudo /opt/suricata/s3-venv/bin/python - <<'PY'
import boto3
s3 = boto3.client("s3", region_name="us-east-1")
r = s3.list_objects_v2(
    Bucket="suricata-evidence-24110349",
    Prefix="suricata/alerts/",
    MaxKeys=5
)
print("HTTP:", r["ResponseMetadata"]["HTTPStatusCode"])
print("Keys returned:", r.get("KeyCount"))
PY
```

![Kiểm tra S3 từ Sensor](../../evidence/week-03/s3-log-storage/screenshots/10b-sensor-s3-access-verification.png)

*Hình 2. Xác minh quyền truy cập S3 từ Sensor bằng phương thức đã triển khai.*

**Trạng thái:** Đã xử lý bằng SDK; không bắt buộc cài AWS CLI vào Sensor.

### 3.3. TR-03 – Nhầm môi trường PowerShell và Linux shell

| Thông báo/hiện tượng | Nguyên nhân | Cách xử lý |
| --- | --- | --- |
| PowerShell không nhận sudo | Lệnh Linux chạy ở terminal Windows | Chuyển sang SSM Session Manager của Sensor |
| PowerShell không nhận RUN_START=... | Cú pháp gán biến POSIX shell | Chạy ở Linux, hoặc dùng cú pháp PS tương ứng khi thực sự cần |
| sh: Write-Host/Get-FileHash: not found | Dán PowerShell vào Linux | Quay về Windows PowerShell |
| else : The term 'else' is not recognized | if đã được thực thi riêng trong PowerShell | Dán cả if/else trong một khối |
| sh: Starting: not found / PASS:: not found | Dán dòng output thành command | Chỉ copy câu lệnh, không copy prompt hoặc output |
| Dấu > xuất hiện liên tục | Shell đang chờ cú pháp còn thiếu (ví dụ heredoc) | Hoàn thành delimiter đúng vị trí hoặc Ctrl+C nếu chưa muốn thực thi |

Ví dụ lỗi if/else đã gặp khi tạo timer file trên Windows. Cách viết an toàn khi nhập tương tác:

```powershell
$TimerPath = Join-Path (Get-Location) 'sensor\systemd\suricata-s3-upload.timer'
if (Test-Path $TimerPath) { Write-Host "NOTICE: Timer file already exists" } else { Write-Host "Timer file does not exist" }
```

Lệnh minh họa chỉ kiểm tra, không ghi đè cấu hình. Khi thực sự tạo file phải dùng nội dung unit đã đối chiếu.

![File timer Windows sau sửa](../../evidence/week-03/s3-log-storage/screenshots/76-windows-s3-systemd-timer-configuration.png)

*Hình 3. Timer file sau khi thao tác đúng trên PowerShell, kích thước 222 bytes và hash được kiểm tra.*

**Trạng thái:** Đã khắc phục. Không cần sửa script Python hoặc IAM để giải quyết lỗi cú pháp của shell.

## 4. VPC Traffic Mirroring và TCP packet reordering

### 4.1. TR-04 – HTTP 200 nhưng alert không xuất hiện ổn định

**Hiện tượng:** Trong giai đoạn đầu, Client truy cập nội dung positive mô phỏng `uid=0(root)` nhưng không phải mọi lượt đều tạo alert SID 2100498 như dự kiến. Việc HTTP 200 chỉ chứng minh kết nối ứng dụng thành công; cần kiểm tra traffic mirror và dữ liệu tại Sensor.

**Phương pháp khoanh vùng:**

- Đối chiếu Client port, HTTP transaction, flow ID và timestamp.
- Kiểm tra Suricata có nạp rule và ghi event không.
- Kiểm tra packet gốc tại Web và mirrored packet ở Sensor, sử dụng PCAP trong nội bộ lab.
- So sánh thứ tự gói trong cùng TCP flow, không chỉ nhìn thứ tự hiển thị giữa nhiều flow.
- Kiểm tra filter, session, SG và hướng response của rule.

```bash
# Sensor: thu một lượng packet giới hạn khi đang có lưu lượng test nội bộ
sudo timeout 20 tcpdump -nn -i ens5 -c 20 'udp port 4789'
# Kiểm tra alert mục tiêu gần nhất
sudo jq -c 'select(.event_type == "alert" and .alert.signature_id == 2100498) |
 {timestamp,flow_id,src_ip,src_port,dest_ip,dest_port,signature:.alert.signature}' \
 /var/log/suricata/eve.json | tail -n 5
```

Lệnh trên hỗ trợ kiểm tra nhanh, không thay thế phép phân tích reordering đầy đủ. Khi không có traffic mới, không thu được packet trong 20 giây không tự chứng minh mirroring hỏng.

### 4.2. Kết quả baseline qua NLB

```mermaid
flowchart LR
    W["Web ENI"] -->|VXLAN| N["Internal NLB"]
    N --> S["Sensor ENI"]
    S --> A["Phân tích TCP flow và Suricata"]
```

Trong tập baseline 10 flow qua NLB, có 7 flow được thống kê có packet reordering. Đây là bằng chứng cho thấy cần đánh giá lại đường truyền mirror; chưa xác định NLB là nguyên nhân duy nhất của mọi trường hợp đảo thứ tự.

![Thống kê packet reordering NLB](../../evidence/week-03/packet-reordering/screenshots/05b-nlb-tcp-order-summary.png)

*Hình 4. Baseline NLB: 7/10 flow quan sát có reordering.*

### 4.3. Thay đổi phương án Direct ENI

Giải pháp được lựa chọn là mirror trực tiếp Web ENI đến Sensor ENI, bỏ NLB ra khỏi đường mirror đang sử dụng. Khi chuyển target phải rà soát SG của Sensor để chấp nhận nguồn VXLAN phù hợp, cập nhật session và xác minh session gắn đúng target. Không cần mở UDP 4789 cho toàn Internet.

![Security Group Direct ENI](../../evidence/week-03/packet-reordering/screenshots/08-sensor-direct-eni-security-group.png)

*Hình 5. Rà soát/điều chỉnh SG phục vụ Direct ENI.*

![Mirror session sau chuyển đổi](../../evidence/week-03/packet-reordering/screenshots/11-mirror-session-after-switch.png)

*Hình 6. Mirror session sau khi chuyển target.*

| Phép thử | Flow có reordering | Tỷ lệ quan sát |
| --- | ---: | ---: |
| NLB baseline | 7/10 | 70% |
| Direct ENI baseline | 1/10 | 10% |
| Direct ENI mở rộng | 0/30 | 0% |

![Baseline Direct ENI](../../evidence/week-03/packet-reordering/screenshots/16-eni-tcp-order-summary.png)

*Hình 7. Tập baseline sau thay đổi Direct ENI.*

![Kiểm thử mở rộng Direct ENI](../../evidence/week-03/packet-reordering/screenshots/27-eni-extended-alert-summary.png)

*Hình 8. Tổng hợp alert trong kiểm thử mở rộng.*

**Kết luận:** Đã giảm thiểu hiện tượng quan sát trong lab; không khẳng định Direct ENI loại bỏ reordering trong mọi môi trường hoặc các sai lệch trước đó chỉ do NLB. Không có bằng chứng NLB bị xóa sau khi chuyển.

### 4.4. Nếu Sensor không nhận mirrored packet (runbook đề xuất)

| Tầng | Kiểm tra |
| --- | --- |
| Client – Web | HTTP 200, đúng private IP và tài nguyên test |
| Source | Web ENI có đúng là nguồn đang chạy |
| Filter | Quy tắc phù hợp TCP 80, cả hướng cần thiết |
| Session | Target, filter, source và session association |
| Security Group | Đường UDP 4789 từ nguồn hợp lệ |
| Sensor | Interface ens5, trạng thái mạng, capture có traffic |

Có thể đọc thông tin mirror session trong PowerShell bằng AWS CLI:

```powershell
aws ec2 describe-traffic-mirror-sessions --region us-east-1 --no-cli-pager
```

Hạ tầng dùng kết nối hợp lệ của Learner Lab. Không xóa session hoặc tạo lại target khi chưa hiểu trạng thái hiện tại.

Tham khảo: [Packet Reordering](packet-reordering.md) và [Architecture](architecture.md).

## 5. Suricata Sensor, Unix socket và Health Service

### 5.1. TR-05 – Kiểm tra khả năng phục hồi Unix socket sau reboot

Thư mục runtime dưới /run có vòng đời gắn với boot; sự tồn tại của socket trước reboot không bảo đảm socket tự xuất hiện sau đó. Dự án có file cấu hình `sensor/runtime-directory.conf` và bài kiểm thử reboot độc lập để xác nhận dịch vụ và socket tự phục hồi. Không suy diễn từ tên ảnh rằng đã có lỗi socket cụ thể trong boot cuối, vì không có toàn bộ log lỗi gốc trong tài liệu tổng hợp này.

**Kiểm tra trước khi thay cấu hình:**

```bash
cat /proc/sys/kernel/random/boot_id
systemctl is-active suricata.service
systemctl cat suricata.service
systemctl show suricata.service -p RuntimeDirectory -p RuntimeDirectoryMode -p User -p Group
sudo journalctl -b -u suricata.service --no-pager -n 80
sudo ss -xl | grep -i suricata || true
```

Nếu mất socket hoặc không khởi động được sau reboot, kiểm tra unit/drop-in, runtime directory, owner và cấu hình socket thực tế. Không tự tạo socket rỗng bằng touch hoặc chmod toàn thư mục 777. So sánh với [runtime-directory.conf](../../sensor/runtime-directory.conf) và đường dẫn đang được Suricata sử dụng trước khi sửa.

![Trạng thái sau reboot](../../evidence/week-03/sensor-reboot-validation/screenshots/05-suricata-autostart-after-reboot.png)

*Hình 9. Suricata tự khởi động sau reboot.*

![Unix socket auto recovery](../../evidence/week-03/sensor-reboot-validation/screenshots/06-unix-socket-auto-recovery.png)

*Hình 10. Kiểm chứng Unix socket trong boot mới.*

**Kết quả:** Suricata tự khởi động, số rule nạp được 53.766, failed/skipped 0/0 ở lần xác minh CloudWatch sau reboot. Có VXLAN và alert thử nghiệm tiếp theo.

![Capture VXLAN sau reboot](../../evidence/week-03/sensor-reboot-validation/screenshots/10-post-reboot-vxlan-capture.png)

*Hình 11. Kiểm tra mirrored traffic sau reboot, bổ sung cho kết quả service active.*

**Trạng thái:** Đã kiểm chứng khả năng phục hồi theo bài test reboot, không phải bảo đảm mọi tình huống mất điện/volume.

### 5.2. TR-06 – Health endpoint trả 404

**Hiện tượng:** Dùng URL gốc thay cho route health có thể trả HTTP 404. Mã 404 không đồng nghĩa process health đã chết.

```bash
systemctl is-active suricata-health.service
curl -i --max-time 5 http://127.0.0.1:8081/health
```

Kết quả mong đợi tại lần thử:

```text
HTTP/1.0 200 OK
{"status": "healthy", "suricata": "active"}
```

Nếu connection refused hoặc timeout, kiểm tra `systemctl status`, journal và listener TCP 8081. Nếu HTTP 200 nhưng không có alert, tiếp tục kiểm tra capture và log nguồn.

![Health service sau reboot](../../evidence/week-03/sensor-reboot-validation/screenshots/08-health-service-after-reboot.png)

*Hình 12. Health endpoint đúng hoạt động sau reboot.*

**Trạng thái:** Đã xử lý URL kiểm tra. Health chỉ là kiểm tra liveness/trạng thái dịch vụ; không chứng minh pipeline E2E.

## 6. CloudWatch Agent và CloudWatch Logs

### 6.1. TR-07 – Permission denied khi cwagent đọc eve.json

**Hiện tượng thực tế:** File log có quyền đọc cho other nhưng truy cập bằng cwagent vẫn thất bại. Thư mục `/var/log/suricata` thuộc suricata:suricata và có mode 770; cwagent không nằm trong group đó ở lần kiểm tra.

```bash
id cwagent
namei -l /var/log/suricata/eve.json
sudo -u cwagent test -r /var/log/suricata/eve.json && echo PASS || echo FAIL
```

![Lỗi truy cập log](../../evidence/week-03/cloudwatch-integration/screenshots/09-cloudwatch-agent-log-permission.png)

*Hình 13. Kiểm tra quyền truy cập file log bằng tài khoản Agent.*

**Nguyên nhân:** Mỗi thư mục cha trên đường dẫn cần quyền traverse (x) đối với tài khoản đọc. Quyền r trên file riêng lẻ không đủ.

**Giải pháp đã thực hiện:** Cài ACL package nếu thiếu setfacl/getfacl; cấp ACL đúng giới hạn cho cwagent.

```bash
# Thực hiện trên Sensor khi đang xử lý đúng lỗi này
sudo apt-get update
sudo apt-get install -y acl
command -v setfacl
sudo setfacl -m u:cwagent:rx /var/log/suricata
sudo setfacl -m u:cwagent:r-- /var/log/suricata/eve.json
sudo getfacl -p /var/log/suricata /var/log/suricata/eve.json
```

Không thay ownership log sang cwagent, không chmod 777 hoặc chuyển Agent sang root chỉ để đọc log. Kiểm tra độc lập:

```bash
sudo -u cwagent test -r /var/log/suricata/eve.json && echo "READ PASS"
sudo -u cwagent test ! -w /var/log/suricata/eve.json && echo "FILE NO-WRITE PASS"
sudo -u cwagent test ! -w /var/log/suricata && echo "DIRECTORY NO-WRITE PASS"
sudo -u cwagent jq -c 'select(.event_type == "alert")' /var/log/suricata/eve.json | tail -n 1
```

![ACL được cấp cho Agent](../../evidence/week-03/cloudwatch-integration/screenshots/09b-cloudwatch-agent-acl-configuration.png)

*Hình 14. Cấu hình ACL r-x cho thư mục và r-- cho file.*

Khả năng đọc đã xác nhận bằng test và jq. ACL không cấp quyền ghi; lệnh test ! -w ở trên là cách kiểm tra bổ sung độc lập, không khẳng định cả hai dòng đã được đọc lại từ ảnh gốc. ACL trên file hiện tại đã kiểm tra lại sau reboot nhưng chưa kiểm thử file mới do log rotation tạo ra.

**Trạng thái:** Đã khắc phục; cần chú ý khi rotation.

### 6.2. TR-08 – JSON cấu hình local rỗng hoặc không khớp Sensor

Trong quá trình đồng bộ cấu hình CloudWatch Agent, file ở repository ban đầu chưa có nội dung do bước sao chép Base64 chưa ghi byte xuống file. Ngoài ra, việc chuyển qua trình soạn thảo có thể thay đổi newline, encoding hoặc BOM.

**Cách xử lý đã dùng:** Xuất Base64 trên Sensor; ghi bytes sau giải mã bằng PowerShell. Không thực hiện hai lệnh trên cùng môi trường.

```bash
# Sensor
sudo jq empty /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json
sudo sha256sum /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json
sudo base64 -w 0 /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json; echo
```

```powershell
# Windows - chỉ ghi khi thực sự cần đồng bộ cấu hình đã xác minh
$b64 = Read-Host 'Paste Base64 configuration'
$path = Join-Path (Get-Location) 'sensor\cloudwatch-agent-config.json'
[System.IO.File]::WriteAllBytes($path, [Convert]::FromBase64String($b64))
Get-Content $path -Raw | ConvertFrom-Json
Get-Item $path
Get-FileHash $path -Algorithm SHA256
```

Kết quả hai file 941 bytes, SHA-256 khớp:

```text
debff501081ed5bc9fd53cc004bad8479411d191934d0b3da5cc64bd661d3ef9
```

![Hash cấu hình Agent trên Sensor](../../evidence/week-03/cloudwatch-integration/screenshots/12a-sensor-cloudwatch-config-hash.png)

*Hình 15. Kiểm tra hash file cấu hình Agent triển khai trên Sensor.*

![Hash cấu hình Agent repository](../../evidence/week-03/cloudwatch-integration/screenshots/12b-repository-cloudwatch-config-hash.png)

*Hình 16. Kiểm tra hash bản lưu Windows.*

**Trạng thái:** Đã khắc phục và đồng bộ byte.

### 6.3. TR-09 – Agent configured nhưng stopped

**Hiện tượng:** Nạp cấu hình bằng fetch-config không kèm `-s`, Agent báo configured nhưng chưa khởi động. Configured và running là hai trạng thái khác nhau.

```bash
sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -m ec2 -a status
systemctl status amazon-cloudwatch-agent.service --no-pager
```

Khi cần nạp lại đúng cấu hình đã xác minh:

```bash
sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl \
 -a fetch-config -m ec2 \
 -c file:/opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json -s
```

Kiểm tra trạng thái Agent, journal/runtime logs, runtime user cwagent và tạo lưu lượng test hợp lệ; xác minh alert mới xuất hiện đúng group/stream.

![Agent running sau nạp cấu hình](../../evidence/week-03/cloudwatch-integration/screenshots/13-cloudwatch-agent-running.png)

*Hình 17. CloudWatch Agent chạy sau khởi động đúng.*

**Trạng thái:** Đã khắc phục.

### 6.4. TR-10 – Logs Insights chưa chọn Log Group hoặc chọn sai time range

**Hiện tượng thực tế:**

- Logs Insights báo thiếu Log Group do SOURCE/scope chưa được chọn.
- Truy vấn log lịch sử trả 3 thay vì 74 alert vì vẫn chọn thời gian lần test mới.

**Khắc phục:** Chọn Region us-east-1, Log Group `/aws/lab/suricata-ids/alerts`; kiểm tra timezone và time range trước khi chạy query.

```text
fields @timestamp, event_type, alert.signature_id, flow_id
| filter event_type = "alert"
| stats count(*) as alerts by alert.signature_id
| sort alerts desc
```

Đối chiếu phạm vi lịch sử từ 17/12/2026 00:00 đến 23/12/2026 15:20 UTC: 74 alert trong 4.632 event local. Tỷ lệ giảm số bản ghi gửi đi là 98,40%. Nếu kiểm tra một run mới chỉ có ba alert mục tiêu, kết quả 3 có thể đúng với phạm vi đó.

![Kiểm tra alert-only](../../evidence/week-03/cloudwatch-integration/screenshots/31-cloudwatch-alert-only-filter-verification.png)

*Hình 18. Đối chiếu loại event và số lượng trong cửa sổ lịch sử.*

**Trạng thái:** Đã khắc phục query scope; không cần restart Agent khi sai bộ lọc giao diện.

### 6.5. Nếu chưa thấy alert mới (runbook đề xuất)

| Kiểm tra | Ý nghĩa |
| --- | --- |
| EVE JSON có alert local đúng timestamp/SID chưa | Xác nhận đầu vào trước khi kiểm tra CloudWatch |
| ACL và runtime user | Agent có thể đọc đúng file |
| Agent running và journal | Phân biệt dừng dịch vụ, lỗi cấu hình, lỗi API |
| Region, group, stream | Tránh tra cứu nhầm tài nguyên |
| IAM và HTTPS endpoint | Điều tra lỗi xác thực/kết nối |
| Log Insights time range và filter | Điều tra lỗi truy vấn hoặc thiếu dữ liệu |
| Độ trễ ingestion | Chờ hợp lý và đối chiếu timestamp; flush 5 giây không phải SLA |

Chi tiết cấu hình và thử nghiệm tại [CloudWatch Integration](cloudwatch-integration.md).

## 7. S3 Uploader và kiểm tra object

### 7.1. TR-11 – Boto3 phiên bản hệ thống không hỗ trợ IfNoneMatch

**Hiện tượng:** Operation model của SDK trên máy chưa cung cấp tham số conditional write cần dùng. Đây là vấn đề phiên bản SDK, không nhất thiết là lỗi bucket.

```bash
sudo /opt/suricata/s3-venv/bin/python - <<'PY'
import boto3, botocore
s3 = boto3.client("s3", region_name="us-east-1")
members = s3.meta.service_model.operation_model("PutObject").input_shape.members
print("Boto3:", boto3.__version__)
print("Botocore:", botocore.__version__)
print("IfNoneMatch supported:", "IfNoneMatch" in members)
PY
```

**Cách giải quyết:** Dùng virtual environment riêng, Boto3/Botocore 1.45.7 đã được kiểm tra; service sử dụng đúng đường dẫn Python venv.

```bash
# Khi cần tạo lại venv theo quy trình triển khai, không sửa Python system tùy tiện
sudo /opt/suricata/s3-venv/bin/python -m pip show boto3 botocore
```

![Xác minh SDK production](../../evidence/week-03/s3-log-storage/screenshots/39-sensor-s3-production-sdk-verification.png)

*Hình 19. Kiểm tra phiên bản SDK và khả năng sử dụng API trong venv.*

**Trạng thái:** Đã khắc phục bằng môi trường Python riêng. Trường hợp deploy mới cần xác minh dependency lại.

### 7.2. TR-12 – Upload trùng object / HTTP 412 PreconditionFailed

Cùng snapshot, GZIP xác định và SHA-256 nén tạo cùng object key. Conditional PutObject với `IfNoneMatch="*"` bảo vệ trường hợp key đã tồn tại. Trong bài test cô lập prefix kiểm thử:

- PutObject đầu tiên: HTTP 200.
- Lần ghi thứ hai cùng key với dữ liệu khác: HTTP 412.
- Object gốc 44 bytes không đổi; Version ID, checksum, ETag và số version được đối chiếu.
- 12/12 điều kiện validation PASS; chỉ một phiên bản và không có delete marker.
- Production checkpoint không thay đổi.

![Conditional write verification](../../evidence/week-03/s3-log-storage/screenshots/64-sensor-s3-conditional-write-verification.png)

*Hình 20. Kiểm tra HTTP 412 và bảo toàn object.*

**Cách xử lý:** HTTP 412 là phản hồi mong đợi trong bài test trùng key. Trong vận hành, kiểm tra lại object thực tế và xác nhận kích thước, checksum/metadata phù hợp dữ liệu cần lưu trước khi coi retry là thành công. Nếu dữ liệu khác, dừng và điều tra; không ghi đè để bỏ lỗi. ETag không mặc định là SHA-256.

**Trạng thái:** Đã kiểm thử idempotency trong phạm vi cùng key; không đảm bảo exactly-once tuyệt đối.

### 7.3. TR-13 – Không xác minh được Object Lock / AccessDenied

Bucket đã xác minh Versioning, SSE-S3 AES256 và bốn tùy chọn Block Public Access. Kiểm tra Object Lock vướng giới hạn IAM; không được kết luận bucket đã bật khóa bất biến hoặc chưa bật chỉ từ AccessDenied.

**Xử lý:** Ghi nhận quyền API bị thiếu, sử dụng quyền hợp lệ trong lab và kiểm tra các thuộc tính đã có bằng chứng. Không đổi policy để vượt explicit deny.

![Cấu hình Versioning](../../evidence/week-03/s3-log-storage/screenshots/04a-s3-bucket-versioning.png)

*Hình 21. Versioning được xác nhận; không phải bằng chứng Object Lock.*

**Trạng thái:** Chưa xác minh Object Lock; không cản trở mục tiêu lưu trữ đã kiểm thử nhưng là giới hạn bảo mật cần ghi nhận.

### 7.4. Nếu upload thành công nhưng kiểm tra integrity thất bại

Đây là runbook đề xuất, chưa có sự cố dữ liệu hỏng thực tế được xác nhận ở E2E cuối.

1. Giữ snapshot và checkpoint tại trạng thái an toàn; lưu journal và key/version.
2. Đối chiếu object mong đợi, content type, metadata, kích thước, checksum.
3. Tải đúng object version khi được cấp quyền, tính lại SHA-256 file nén và giải nén.
4. So sánh payload đã giải nén với nguồn local phù hợp cửa sổ.
5. Không dựa riêng HTTP 200 để kết luận dữ liệu chính xác; không xóa snapshot/chỉnh checkpoint trước khi xác minh.

Trong test cuối, object 717 bytes giải nén thành 3.617 bytes, SHA-256 local và S3 khớp, dữ liệu từng byte giống nhau, 12/12 integrity checks PASS.

![S3 download và integrity](../../evidence/week-03/s3-log-storage/screenshots/95-sensor-s3-e2e-data-integrity-verification.png)

*Hình 22. Mẫu kết quả thành công dùng để đối chiếu khi điều tra lỗi integrity.*

## 8. Scheduler, checkpoint và cơ chế phục hồi

### 8.1. TR-14 – Window không có alert

**Hiện tượng thực tế:**

```text
Total alerts: 0
SKIP: No alerts found
PASS: Uploader completed successfully
PASS: Checkpoint advanced ...
PASS: Processed snapshot removed
```

Đây là trạng thái bình thường của bước xử lý cửa sổ không chứa alert. Scheduler không tạo object GZIP rỗng. Checkpoint vẫn tiến vì cửa sổ đã được kiểm tra thành công.

Trong lần systemd service chạy thủ công, 12 window từ 16:25–17:25 UTC không có alert. Checkpoint tiến đến 17:25, pending rỗng, production S3 vẫn có một object lịch sử 611 bytes đã upload trước đó.

![Checkpoint sau chạy service](../../evidence/week-03/s3-log-storage/screenshots/71-sensor-s3-systemd-service-checkpoint-verification.png)

*Hình 23. Checkpoint tiến, thư mục pending không còn snapshot của batch.*

**Trạng thái:** Bình thường. Nếu biết chắc có alert trong window mà báo 0, kiểm tra timestamp nguồn, ranh giới [start,end), file nguồn và checkpoint; không bỏ qua lỗi dữ liệu.

### 8.2. TR-15 – Uploader thất bại giữa cửa sổ

**Mục tiêu kiểm soát:** Không mất dữ liệu do checkpoint chạy trước uploader.

```mermaid
flowchart TD
    C["Đọc checkpoint start"] --> P["Tạo / dùng lại snapshot window"]
    P --> U["Uploader"]
    U --> V{"Thành công và xác minh?"}
    V -->|Không| F["Checkpoint không tiến; giữ snapshot"]
    F --> R["Retry cửa sổ cũ"]
    R --> P
    V -->|Có| K["Ghi checkpoint mới"]
    K --> D["Dọn snapshot đã xử lý"]
```

Bài kiểm thử sử dụng checkpoint/pending riêng, window 16:20–16:25 UTC đã có production object hợp lệ. Lượt đầu giả lập uploader lỗi: checkpoint test giữ 16:20, snapshot ba alert còn nguyên. Lượt thứ hai retry snapshot có hash khớp, uploader xác minh object đã tồn tại và SKIP hợp lệ, checkpoint test tiến 16:25.

![Failure recovery](../../evidence/week-03/s3-log-storage/screenshots/61-sensor-s3-scheduler-failure-recovery-test.png)

*Hình 24. Failure recovery test: không tiến checkpoint khi uploader lỗi.*

![Idempotent retry](../../evidence/week-03/s3-log-storage/screenshots/62-sensor-s3-scheduler-idempotency-verification.png)

*Hình 25. Retry tái sử dụng snapshot, không tạo version trùng.*

Production checkpoint, Version ID, ETag, checksum và số phiên bản vẫn không đổi sau bài test. Đây là sự cố giả lập để kiểm chứng cơ chế retry, không phải sự cố mất mạng thật.

**Nếu xảy ra lỗi trong production của lab:** Dùng journal xác định lỗi trước tiên (IAM, mạng, SDK, integrity, quyền filesystem); giữ snapshot, không nhảy checkpoint, xác minh object đã tồn tại hay chưa và cho scheduler retry theo cấu hình.

**Trạng thái:** Đã kiểm thử.

### 8.3. TR-16 – Scheduler bị gọi đồng thời

Một service thủ công và timer có thể cùng muốn xử lý state trên Sensor. Scheduler dùng file lock non-blocking trên `upload.lock`. Bài test cho một process giữ lock, process thứ hai báo:

```text
SKIP: Another scheduler instance is running
```

Sau khi process đầu giải phóng lock, có thể lấy lại khóa. State production giữ nguyên.

![File locking test](../../evidence/week-03/s3-log-storage/screenshots/63-sensor-s3-scheduler-file-locking-test.png)

*Hình 26. Kiểm tra lock và chống xử lý song song.*

**Xử lý:** Kiểm tra process/service đang chạy thay vì xóa file lock trong khi process còn giữ khóa. File lock chỉ bảo vệ các process cùng state directory trên một host.

**Trạng thái:** Đã kiểm thử.

### 8.4. TR-17 – Backlog lớn sau thời gian ngừng xử lý

**Hiện tượng:** Dry-run 23/12 lúc 23:20 ghi nhận 82 pending windows, mỗi window 5 phút, max 12 mỗi lần chạy. Đây là dữ liệu tồn đọng theo thời gian, không phải 82 object bị upload lỗi.

- Sau lần chạy service thủ công: checkpoint 17:25.
- Timer 23:40: checkpoint 18:25.
- Timer 23:45: checkpoint 19:25.
- Lúc 23:48:14: 52 cửa sổ (260 phút) còn chờ.
- Timer 23:50: checkpoint 20:25.
- Lúc 00:11:54 ngày 24/12: checkpoint và eligible end đều 00:05, pending = 0.

Công thức:

```text
eligible_end = floor((now_epoch - grace_seconds) / window_seconds) * window_seconds
pending_windows = max(0, floor((eligible_end - next_start_epoch) / window_seconds))
```

Window = 300 giây, grace = 120 giây. Tại chu kỳ bắt kịp, nếu xử lý 12 window thành công và có thêm 1 window đủ điều kiện từ thời gian trôi qua, backlog giảm ròng khoảng 11 window. Thực tế còn phụ thuộc vào thời gian xử lý và lỗi có thể xảy ra.

Kiểm tra bằng dry-run, không tiến checkpoint:

```bash
sudo /opt/suricata/s3-venv/bin/python \
 /opt/suricata/scripts/scheduled-s3-upload.py --dry-run --max-windows 12
```

![Backlog recovery verification](../../evidence/week-03/s3-log-storage/screenshots/82-sensor-s3-timer-backlog-recovery-verification.png)

*Hình 27. Minh chứng theo dõi tiến độ backlog tự động.*

**Khắc phục:** Để timer chạy theo lịch, kiểm tra completed windows và pending giảm theo thời gian. Không sửa checkpoint nhảy đến thời gian hiện tại chỉ để backlog về 0. Lúc giữa hai tick, có thể tạm thời phát sinh một window đủ điều kiện mới; đây không tự động là lỗi.

**Trạng thái:** Đã bắt kịp tại mốc 00:11:54 UTC.

### 8.5. TR-18 – Nguồn log bị rotation, truncate hoặc thay thế

Đây là tình huống rủi ro cần lưu ý, không phải một bài test rotation hoàn chỉnh đã PASS. Checkpoint ghi source_device, source_inode và source_size. Scheduler kiểm tra thuộc tính nguồn để tránh tiếp tục sai khi phát hiện thay đổi bất thường.

```bash
sudo stat -c 'Device: %d | Inode: %i | Size: %s' /var/log/suricata/eve.json
sudo cat /var/lib/suricata-s3-upload/checkpoint.json
sudo ls -lah /var/lib/suricata-s3-upload/pending/
sudo ls -lah /var/log/suricata/
```

Nếu device/inode khác, hoặc size nhỏ hơn giá trị đã ghi, điều tra rotation/truncate/khôi phục file; bảo toàn log cũ, pending và checkpoint. Không sửa thông tin inode trong checkpoint chỉ để scheduler bỏ qua kiểm tra. Cần có quy trình riêng để xác định window chưa lưu trong log cũ và xử lý backfill phù hợp. Cùng inode và size không giảm không chứng minh nguồn không từng bị truncate rồi tăng lại.

**Trạng thái:** Kiểm tra phòng vệ đã được đưa vào thiết kế; chưa xác minh hỗ trợ đầy đủ chuỗi log rotated hoặc bản ghi đến trễ sau grace.

## 9. systemd Service và Timer

### 9.1. TR-19 – SHA-256 service unit Windows không khớp Linux

**Hiện tượng thực tế:** File service Windows ban đầu 674 bytes vì CRLF, sau chuyển LF còn 645 bytes do thiếu newline cuối. File chuẩn triển khai là 646 bytes. Nội dung nhìn giống nhau nhưng byte khác nên SHA-256 khác.

**Xử lý:** Chuẩn hóa UTF-8 không BOM, LF và một newline cuối file; kiểm tra hash, kích thước cả hai hệ điều hành. Ví dụ Windows (chỉ áp dụng khi thực sự cần chuẩn hóa file đã xác minh, không chạy trên file có thay đổi chưa lưu):

```powershell
$path = (Resolve-Path '.\sensor\systemd\suricata-s3-upload.service').Path
$content = [System.IO.File]::ReadAllText($path)
$content = $content.Replace("`r`n", "`n").Replace("`r", "`n")
$content = $content.TrimEnd([char]10) + "`n"
[System.IO.File]::WriteAllText($path, $content, [System.Text.UTF8Encoding]::new($false))
Get-Item $path
Get-FileHash $path -Algorithm SHA256
```

Trên Sensor:

```bash
sudo stat -c '%U:%G %a %s %n' /etc/systemd/system/suricata-s3-upload.service
sudo sha256sum /etc/systemd/system/suricata-s3-upload.service
sudo sha256sum /etc/systemd/system/suricata-s3-upload.timer
```

| File | Size | SHA-256 cuối cùng |
| --- | ---: | --- |
| service | 646 | `638bbdcffa49aa3eff809379cd43d5d2a75e678d81d7012fa4ec9dfe893e6336` |
| timer | 222 | `5fedabcbba5e755121f9814bc125699da83ea3ab1e787bc048ded36f9d17f468` |

![Service unit Windows](../../evidence/week-03/s3-log-storage/screenshots/65-windows-s3-systemd-service-configuration.png)

*Hình 28. File service trong repository sau chuẩn hóa.*

![Service unit Sensor](../../evidence/week-03/s3-log-storage/screenshots/66-sensor-s3-systemd-service-installation.png)

*Hình 29. File service trên EC2 và kiểm tra hash.*

**Trạng thái:** Đã khắc phục. Nếu cố ý chỉnh cấu hình thì hash mới là bình thường, cần cập nhật evidence.

### 9.2. TR-20 – systemd-analyze cảnh báo special user nobody

Thông báo thực tế khi verify timer/service:

```text
/etc/systemd/system/suricata-health.service:8:
Special user nobody configured, this is not safe!
```

Cảnh báo thuộc `suricata-health.service`, không phải lỗi cú pháp của S3 service/timer. Lần verify trả exit code 0, daemon-reload cũng 0.

```bash
sudo systemd-analyze verify /etc/systemd/system/suricata-s3-upload.timer
echo "verify exit code: $?"
systemctl cat suricata-health.service
```

![Verify systemd timer](../../evidence/week-03/s3-log-storage/screenshots/75-sensor-s3-systemd-timer-validation.png)

*Hình 30. Syntax verification thành công, đồng thời ghi nhận cảnh báo health service.*

**Xử lý:** Không nhầm cảnh báo thành lỗi fail của timer; không bỏ qua vấn đề hardening. Đề xuất đánh giá tài khoản chuyên dụng cho health service, quyền đọc cần thiết và chạy lại health/reboot test sau thay đổi. Việc đổi user chưa được xác nhận đã thực hiện.

**Trạng thái:** S3 unit đã verify; cảnh báo bảo mật còn cần xem xét.

### 9.3. TR-21 – Service inactive/dead mặc dù status success

Service dùng Type=oneshot, RemainAfterExit=no. Khi batch hoàn thành, việc service về inactive/dead là bình thường. Lần chạy đầu:

```text
Service start exit code: 0
Result=success
ExecMainStatus=0
ActiveState=inactive
SubState=dead
```

Các timestamp ExecMain có thể trống ở thời điểm lấy thuộc tính; dùng journal và checkpoint bổ sung thay vì chỉ dựa vào một trường trạng thái.

```bash
systemctl show suricata-s3-upload.service --no-pager \
 -p Result -p ActiveState -p SubState -p ExecMainCode -p ExecMainStatus
sudo journalctl -u suricata-s3-upload.service --no-pager -n 40
```

![Lần chạy systemd service](../../evidence/week-03/s3-log-storage/screenshots/69-sensor-s3-systemd-service-execution.png)

*Hình 31. Service chạy thành công và trở về inactive.*

**Trạng thái:** Bình thường. Không enable trực tiếp service static chỉ vì thấy inactive; timer là unit được enable. Nếu Result=failed, tìm lỗi đầu tiên trong journal.

### 9.4. TR-22 – No entries do chưa đến lịch timer

**Hiện tượng thực tế:** Timer enable lúc 23:36:12 UTC; Trigger 23:40. Truy vấn journal ngay sau khi kích hoạt trả `-- No entries --`. Sau đó journal xác nhận service được kích hoạt lúc 23:40 và 23:45, mỗi lần hoàn thành 12 cửa sổ backlog.

```bash
date -u
systemctl is-enabled suricata-s3-upload.timer
systemctl is-active suricata-s3-upload.timer
systemctl list-timers --all suricata-s3-upload.timer --no-pager
systemctl show suricata-s3-upload.timer --no-pager \
 -p ActiveState -p SubState -p NextElapseUSecRealtime -p LastTriggerUSec
```

![Timer activation](../../evidence/week-03/s3-log-storage/screenshots/77-sensor-s3-systemd-timer-activation.png)

*Hình 32. Timer enabled và active waiting.*

![Nhiều lần tự chạy](../../evidence/week-03/s3-log-storage/screenshots/81-sensor-s3-timer-multiple-automatic-executions.png)

*Hình 33. Journal xác nhận hai lần service được timer kích hoạt.*

Lịch timer `OnCalendar=*-*-* *:00/5:00 UTC`, Persistent=true. Trong kiểm thử E2E lúc 00:32, journal cho khoảng 00:35–00:39 chưa có log vì mốc đó vẫn ở tương lai. Sau 00:35 đã có đầy đủ kết quả. Không chạy service thủ công khi đang chứng minh timer tự kích hoạt.

**Nếu đã qua nhiều tick mà vẫn không chạy:** kiểm tra timer enabled/active, clock, lịch, unit name, service đang chạy hay không, journal cả timer và service. systemd không chạy lặp vô hạn bằng oneshot khi batch chưa kết thúc. Nếu unit được thay đổi, kiểm tra syntax và daemon-reload theo quy trình bảo trì.

**Trạng thái:** Bình thường, lần chạy tự động đã được xác minh.

### 9.5. TR-23 – Kiểm thử khôi phục sau reboot không làm mất checkpoint

Trước reboot, checkpoint 00:05 UTC, pending rỗng; timer enabled. Sau reboot boot ID thay đổi và uptime gần 0; Suricata, health, CW Agent active; timer enabled/active. Service chạy lại trong boot mới:

| Lượt | Checkpoint đầu | Checkpoint sau | Kết quả |
| --- | --- | --- | --- |
| 00:15:35–00:15:40 | 00:05 | 00:10 | PASS |
| 00:20:00–00:20:02 | 00:10 | 00:15 | PASS |

![Sau reboot, dịch vụ hoạt động](../../evidence/week-03/s3-log-storage/screenshots/84-sensor-s3-post-reboot-service-verification.png)

*Hình 34. Kiểm tra boot ID, các service và health HTTP 200.*

![Checkpoint continuity](../../evidence/week-03/s3-log-storage/screenshots/85-sensor-s3-post-reboot-checkpoint-continuity.png)

*Hình 35. Checkpoint được duy trì và cập nhật sau reboot.*

![Automatic execution sau reboot](../../evidence/week-03/s3-log-storage/screenshots/86-sensor-s3-post-reboot-automatic-execution.png)

*Hình 36. Journal boot mới xác nhận tiến độ scheduler.*

**Trạng thái:** Đã kiểm thử. Khôi phục checkpoint của log đã có không có nghĩa Sensor thu nhận được traffic trong thời gian tắt.

## 10. Kiểm thử End-to-End và đối chiếu kết quả

### 10.1. TR-24 – Không thấy HTTP event tương ứng dù alert đã xuất hiện

Trước lần reboot CloudWatch, ba positive flow có đủ HTTP event và SID 2100498, nhưng negative HTTP event chưa xác minh được. Sau reboot lặp lại bốn test bằng Run ID mới, đối chiếu HTTP status, flow ID, port, SID; cả bốn đạt yêu cầu.

Ở lần E2E S3 cuối, truy vấn local tức thời chỉ hiển thị hai HTTP transaction có marker, dù ba request từ Client HTTP 200 và ba alert mục tiêu đều được ghi nhận. Không bổ sung bản ghi thiếu bằng suy đoán.

```bash
# Truy vấn marker của lần E2E cuối, trên Sensor
sudo jq -c 'select(.event_type == "http" and
 ((.http.url // "") | contains("week3-s3-e2e=20261224T002637Z")))
 | {timestamp,flow_id,url:.http.url,status:.http.status}' /var/log/suricata/eve.json
```

![Alert detection local](../../evidence/week-03/s3-log-storage/screenshots/90-sensor-s3-automatic-e2e-alert-detection.png)

*Hình 37. HTTP event và các alert SID mục tiêu mới tại Sensor.*

**Cách đánh giá:** Tách tiêu chí HTTP request, HTTP event, alert detection và pipeline alert. Không có HTTP event không đồng nghĩa không có alert; không khẳng định nguyên nhân gốc khi chưa phân tích packet/stream đầy đủ.

**Trạng thái:** Negative HTTP event đã được xác minh ở lần CloudWatch retest; sự thiếu HTTP event đầu trong truy vấn S3 cuối vẫn là giới hạn quan sát.

### 10.2. TR-25 – Tại sao ba request lại có bốn alert?

Lần E2E 24/12/2026 có ba request ở 00:26:52–00:26:56 UTC. Window 00:25–00:30 chứa:

| Signature ID | Số alert | Ý nghĩa |
| --- | ---: | --- |
| 2100498 | 3 | Alert mục tiêu từ response mô phỏng |
| 2210044 | 1 | SURICATA STREAM Packet with invalid timestamp |
| Tổng | 4 | Toàn bộ alert cần lưu trong cửa sổ |

SID 2210044 xuất hiện trên cùng flow đầu tiên. Một flow có thể kích hoạt nhiều signature. Không xóa alert bổ sung nhằm ép tổng số về 3. Nguyên nhân gốc của stream alert chưa có phân tích riêng; không xem nó là bằng chứng chắc chắn của một cuộc tấn công hoặc NLB.

```bash
sudo jq -c 'select(.event_type == "alert" and
 (.flow_id == 1364709157172457 or .flow_id == 1691483927668211 or
  .flow_id == 41857281236267))
 | {timestamp,flow_id,sid:.alert.signature_id,signature:.alert.signature}' \
 /var/log/suricata/eve.json
```

Khi đối chiếu full window, cần dùng timestamp trong cửa sổ, identity alert (bao gồm SID) và số lần xuất hiện; không chỉ so sánh tập flow ID.

| Nơi kiểm tra | Tổng alert | Alert kiểm thử SID 2100498 |
| --- | ---: | ---: |
| Sensor | 4 | 3 |
| CloudWatch | 4 | 3 |
| S3 | 4 | 3 |

![Đối chiếu CloudWatch](../../evidence/week-03/s3-log-storage/screenshots/91-sensor-s3-e2e-cloudwatch-verification.png)

*Hình 38. Ba alert mục tiêu trong CloudWatch khớp flow ID local.*

![Kết quả journal S3 tự động](../../evidence/week-03/s3-log-storage/screenshots/92-sensor-s3-e2e-automatic-upload-journal.png)

*Hình 39. Scheduler ghi nhận bốn alert, upload HTTP 200 và cập nhật checkpoint.*

![Three-way verification](../../evidence/week-03/s3-log-storage/screenshots/96-sensor-s3-e2e-three-way-verification.png)

*Hình 40. Cả bốn danh tính alert khớp tại ba nơi và integrity PASS.*

**Kết quả:** Timer chạy 00:35:00–00:35:02, hoàn thành cửa sổ 00:25–00:30; checkpoint tiến 00:30; snapshot được dọn; object 717 bytes, size reduction 80,18%. Metadata 8/8 PASS, integrity 12/12 PASS. So sánh từng byte áp dụng cho JSONL local và dữ liệu S3 sau giải nén; CloudWatch được đối chiếu danh tính alert, không tuyên bố byte-by-byte.

**Trạng thái:** Pipeline alert đạt PASS; nguyên nhân stream alert chưa xác minh riêng.

## 11. Bảng tổng hợp sự cố và trạng thái

| ID | Vấn đề | Biện pháp chính | Kết quả |
| --- | --- | --- | --- |
| TR-01 | Token không hợp lệ / quyền Lab | Làm mới phiên hợp lệ, STS, kiểm tra quyền | Đã khắc phục token |
| TR-02 | Sensor thiếu aws CLI | Boto3 và instance profile | Đã xử lý |
| TR-03 | Nhầm shell / else / output thành lệnh | Tách PowerShell, SSM, nhập đủ khối lệnh | Đã khắc phục |
| TR-04 | Reordering và alert thiếu ổn định | Phân tích packet, Direct ENI | Đã giảm thiểu |
| TR-05 | Rủi ro Unix socket sau reboot | Kiểm tra runtime configuration và reboot | Đã kiểm thử |
| TR-06 | Health URL 404 | Dùng /health | Đã xử lý |
| TR-07 | cwagent Permission denied / thiếu ACL tool | Cài acl, cấp read/traverse | Đã khắc phục |
| TR-08 | JSON config rỗng hoặc hash lệch | Base64 WriteAllBytes, đối chiếu hash | Đã khắc phục |
| TR-09 | Agent configured nhưng stopped | fetch-config kèm -s | Đã khắc phục |
| TR-10 | Sai query scope/time range | Đúng group và UTC window | Đã khắc phục |
| TR-11 | SDK thiếu IfNoneMatch | Python venv, Boto3 1.45.7 | Đã khắc phục |
| TR-12 | Object trùng key / HTTP 412 | Conditional write và verify | Đã kiểm thử |
| TR-13 | Object Lock AccessDenied | Ghi nhận giới hạn IAM | Chưa xác minh |
| TR-14 | Window rỗng | SKIP hợp lệ, checkpoint tiến | Bình thường |
| TR-15 | Uploader thất bại | Giữ checkpoint/snapshot, retry | Đã kiểm thử giả lập |
| TR-16 | Chạy scheduler đồng thời | Local file lock | Đã kiểm thử |
| TR-17 | Backlog lớn | Batch 12, timer tự bắt kịp | Đã kiểm chứng pending = 0 |
| TR-18 | Log rotation/truncate | Kiểm tra nguồn, dừng an toàn | Chưa kiểm thử đầy đủ |
| TR-19 | Hash unit Windows/Linux khác | LF UTF-8 không BOM, newline cuối | Đã khắc phục |
| TR-20 | Warning user nobody | Phân biệt warning với syntax fail | Hardening còn xem xét |
| TR-21 | Service inactive/dead | Xác minh oneshot thành công bằng journal | Bình thường |
| TR-22 | Journal No entries trước tick | Kiểm tra NEXT, chờ tự chạy | Bình thường |
| TR-23 | Checkpoint sau reboot | Persistent timer và state lưu trên disk | Đã kiểm thử |
| TR-24 | HTTP event thiếu trong truy vấn | Retest / đối chiếu alert riêng | Một phần chưa xác minh |
| TR-25 | 4 alert từ 3 request | Đếm theo SID và identity | E2E PASS, root cause alert phụ chưa xác minh |

Bảng liệt kê 25 nhóm trường hợp, không phải 25 lỗi đã xảy ra hoặc 25 sự cố đều đã được giải quyết. Một số là hành vi bình thường hoặc test kiểm soát.

## 12. Quy trình bảo trì và các vấn đề chưa kiểm chứng

### 12.1. Checklist xử lý khi phát sinh sự cố

- [ ] Ghi thời gian UTC, hostname, instance ID và boot ID nếu liên quan.
- [ ] Kiểm tra Client → Web HTTP, Sensor health và service.
- [ ] Kiểm tra Traffic Mirroring, capture, EVE JSON và SID mục tiêu.
- [ ] So sánh local, CloudWatch và S3 theo đúng cửa sổ.
- [ ] Xem timestamp timer và checkpoint trước/sau, pending snapshot, journal.
- [ ] Xác minh IAM, quyền log, SDK version, file hash khi có liên quan.
- [ ] Giữ evidence trước khi thay cấu hình.
- [ ] Chỉ thay đổi trong phạm vi có quyền; retry đúng snapshot nếu cần.
- [ ] Tạo test run mới có marker riêng và xác minh kết quả.
- [ ] Cập nhật tài liệu và commit cấu hình đã kiểm tra, không commit credentials/PCAP thô.

### 12.2. Khi cần cập nhật script hoặc systemd unit

Quy trình đề xuất: dừng timer có kiểm soát (ngừng lịch tự động trong thời gian bảo trì), chờ service đang chạy hoàn thành, sao lưu checkpoint và các snapshot cần giữ vào vùng bảo mật, kiểm tra hash phiên bản cũ/mới. Xác minh syntax, reload unit khi thay đổi, kiểm tra dependency, quyền, dry-run rồi bật lại timer. Không stop cưỡng bức một batch hoặc xóa pending nếu chưa đánh giá rủi ro mất dữ liệu. Không thực hiện quy trình bảo trì chỉ vì đang đọc tài liệu.

### 12.3. Hạn chế cần tiếp tục kiểm thử

| Hạn chế | Đề xuất |
| --- | --- |
| Log rotation và event đến trễ | Kiểm thử xoay log, backfill và grace/watermark; giữ dữ liệu chưa xử lý |
| Snapshot mồ côi khi crash sau checkpoint commit | Thiết kế cleanup có đối chiếu object và checkpoint |
| Một AZ, một Sensor | Đánh giá failover, mất volume, mất capture trong thời gian downtime |
| File lock local | Thiết kế phối hợp nhiều Sensor nếu mở rộng |
| Stream alert SID 2210044 / HTTP event thiếu | Phân tích packet và stream riêng, không kết luận từ signature |
| CPU/I/O khi log ngày càng lớn | Benchmark quét log/backlog; xem xét offset/index |
| IAM LabRole và Object Lock | Xác minh quyền tối thiểu và thiết kế retention/immutability |
| Health user nobody | Đánh giá hardening với tài khoản chuyên dụng |
| Theo dõi backlog, upload failure, disk | Thiết kế metrics/alarms; chưa xác minh đã triển khai |

### 12.4. Tài liệu liên quan và vị trí evidence

- [Architecture](architecture.md): sơ đồ và trạng thái kiến trúc cuối.
- [Packet Reordering](packet-reordering.md): phân tích và thực nghiệm trước/sau Direct ENI.
- [Sensor Reboot Validation](sensor-reboot-validation.md): kiểm tra runtime, socket và health.
- [CloudWatch Integration](cloudwatch-integration.md): ACL, cấu hình, query và so sánh alert.
- [S3 Log Storage](s3-log-storage.md): toàn bộ triển khai uploader, scheduler, timer và 102 ảnh.
- [Evidence Week 3](../../evidence/week-03/): thư mục evidence từng hạng mục.

Các ảnh trên được trích theo đúng tên file trong danh sách evidence đã cung cấp. Tài liệu giữ đường dẫn tương đối từ docs/week-03/troubleshooting.md; không tạo lại ảnh hoặc chỉnh sửa output terminal. Một số nhóm lỗi không có ảnh riêng được nhận diện, nên dùng đoạn console thực tế đã cung cấp, ảnh kết quả xác minh hoặc tài liệu chuyên đề; không gán ảnh không liên quan làm minh chứng lỗi.

## 13. Kết luận

Quá trình triển khai Week 3 cho thấy hệ thống giám sát mạng trên AWS cần được kiểm tra từ nhiều tầng, không chỉ dựa vào việc EC2 và dịch vụ đang active. Các vấn đề về packet reordering, ACL, IAM tạm thời, Agent, JSON/line ending và SDK được khoanh vùng và xử lý dựa trên nhật ký, packet capture, trạng thái dịch vụ và checksum.

Giải pháp Direct ENI cải thiện kết quả reordering trong các mẫu thử. CloudWatch Agent hoạt động đúng với quyền đọc log cần thiết; S3 Uploader và Scheduler được kiểm chứng retry, conditional write, locking, backlog và reboot. Những hiện tượng như HTTP 412 trong bài test ghi trùng, window không alert, service oneshot inactive hoặc journal chưa có log trước tick được phân biệt với lỗi thực sự.

Lần E2E cuối đối chiếu đủ bốn alert ở Sensor, CloudWatch và S3; local JSONL và dữ liệu S3 tải về khớp từng byte. Đây là kết quả trong phạm vi môi trường lab, không loại bỏ các vấn đề chưa được kiểm thử như rotation đầy đủ, late events, mất Sensor, Object Lock hay nguyên nhân cụ thể của stream alert. Việc ghi nhận rõ giới hạn giúp tài liệu có thể dùng làm cơ sở vận hành, bảo trì và cải tiến tiếp theo.
