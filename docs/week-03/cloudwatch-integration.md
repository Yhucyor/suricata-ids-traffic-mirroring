# Week 3 – Tích hợp Suricata IDS với Amazon CloudWatch Logs

- **Môn học:** Cloud Computing đợt 2 – HK1 2026–2027.
- **Sinh viên:** Nguyễn Trọng Thức – 24110349.
- **Hạng mục:** 4 – CloudWatch Integration.
- **Ngày triển khai và kiểm thử chính:** 23/12/2026.
- **Region:** us-east-1 (N. Virginia).
- **Trạng thái:** Hoàn thành triển khai và kiểm thử kỹ thuật trong môi trường AWS Learner Lab.

> Các mốc thời gian trong tài liệu sử dụng UTC, trừ khi có ghi chú khác. Các số liệu là kết quả thực nghiệm trong lab; không phải cam kết hiệu năng hoặc độ tin cậy của hệ thống trong môi trường production.

## 1. Mục tiêu

Tích hợp hệ thống Suricata IDS đã triển khai ở các hạng mục trước với Amazon CloudWatch Logs nhằm quản lý và phân tích cảnh báo tập trung. CloudWatch Agent đọc dữ liệu EVE JSON trên Sensor, lọc các sự kiện có `event_type = "alert"` và chuyển tiếp lên CloudWatch.

Các mục tiêu cụ thể:

- Cài đặt CloudWatch Agent trên EC2 Sensor và sử dụng IAM instance profile của Learner Lab.
- Cho phép Agent đọc log Suricata bằng ACL, không cấp quyền ghi log cho tài khoản `cwagent`.
- Chỉ chuyển các sự kiện alert lên CloudWatch, giữ các sự kiện khác trong file log local.
- Kiểm tra luồng Client – Web Server – Traffic Mirroring – Suricata – CloudWatch bằng kịch bản kiểm thử nội bộ.
- Đối chiếu số lượng, signature ID, flow ID và cổng kết nối giữa log local và CloudWatch.
- Đo độ trễ tiếp nhận log bằng CloudWatch Logs Insights.
- Kiểm thử khả năng tự khởi động và tiếp tục chuyển tiếp cảnh báo sau reboot Sensor.

## 2. Kiến trúc và thông tin môi trường

### 2.1. Luồng hoạt động

```mermaid
flowchart TD
    C["EC2 Client – 10.20.1.10"] -->|HTTP TCP 80| W["EC2 Web Server – 10.20.1.20"]
    W -->|VPC Traffic Mirroring – VXLAN UDP 4789| S["EC2 Suricata Sensor – 10.20.2.20, ens5"]
    S --> E["/var/log/suricata/eve.json"]
    E --> A["CloudWatch Agent – cwagent"]
    A -->|Include alert only – HTTPS 443| CW["CloudWatch Logs"]
    CW --> Q["Logs Insights / Log Analytics"]
```

Trong các lần kiểm thử của hạng mục này, Traffic Mirroring sử dụng Direct ENI làm đích sau khi đã so sánh với phương án NLB ở hạng mục trước. Suricata nhận bản sao lưu lượng VXLAN và phát hiện theo signature. Agent không đảm nhiệm việc phát hiện tấn công mà chỉ đọc, lọc và chuyển tiếp log. Việc ghi log local vẫn được duy trì.

### 2.2. Thành phần triển khai

| Thành phần | Thông tin |
| --- | --- |
| VPC | suricata-vpc – 10.20.0.0/16 |
| App subnet | 10.20.1.0/24 |
| Monitor subnet | 10.20.2.0/24 |
| Client | suricata-client – 10.20.1.10 |
| Web Server | suricata-web – 10.20.1.20, HTTP TCP 80 |
| Sensor | suricata-sensor – 10.20.2.20, Ubuntu 24.04 LTS |
| Sensor instance ID | i-0818a0f51591b1f47 |
| Capture interface | ens5 |
| Capture mode | AF_PACKET_DEV |
| Suricata rules | 53.766 rules loaded; 0 failed; 0 skipped (xác nhận sau reboot) |
| Health endpoint | http://127.0.0.1:8081/health |
| IAM | LabRole / LabInstanceProfile của Learner Lab |
| CloudWatch Agent version | 1.300075.0b2061 |
| Runtime user | cwagent (UID 999, GID 988 tại thời điểm kiểm tra) |

### 2.3. Đích lưu trữ CloudWatch

| Thuộc tính | Giá trị |
| --- | --- |
| Region | us-east-1 |
| Log group | /aws/lab/suricata-ids/alerts |
| Log stream | suricata-sensor-i-0818a0f51591b1f47 |
| Stream template | suricata-sensor-{instance_id} |
| Retention | 60 ngày (xác nhận qua AWS CLI) |
| File nguồn | /var/log/suricata/eve.json |
| File cấu hình trên Sensor | /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json |
| File cấu hình trong Git | [sensor/cloudwatch-agent-config.json](../../sensor/cloudwatch-agent-config.json) |

Hạng mục này chỉ xác minh CloudWatch Logs. Lưu trữ S3, metric filter, CloudWatch Alarm và dashboard vận hành nếu cần sẽ thuộc phạm vi triển khai/kiểm thử riêng; chưa được coi là hoàn thành bởi tài liệu này.

## 3. Kiểm tra điều kiện trước tích hợp

Kiểm tra instance profile được gắn vào Sensor, Log Group ở đúng Region, khả năng truy cập endpoint CloudWatch và tình trạng file EVE JSON. Sử dụng quyền của môi trường Learner Lab, không tạo IAM user hoặc role mới.

Các lệnh kiểm tra trên Sensor:

```bash
date -u
hostname
sudo systemctl is-active suricata suricata-health
sudo suricatasc -c iface-list
sudo jq -c 'select(.event_type == "alert")' /var/log/suricata/eve.json | tail -n 1
```

Kiểm tra Log Group trên Windows PowerShell bằng AWS CLI đã được cấu hình với thông tin đăng nhập Lab hợp lệ:

```powershell
aws logs describe-log-groups `
    --region us-east-1 `
    --log-group-name-prefix "/aws/lab/suricata-ids/alerts" `
    --query "logGroups[].{Name:logGroupName,Retention:retentionInDays,Bytes:storedBytes}" `
    --output table --no-cli-pager
```

Kết quả: Log Group tồn tại, retention 60 ngày. Giá trị storedBytes ban đầu quan sát được là 0, nhưng không dùng riêng giá trị này để kết luận chưa có sự kiện; việc tiếp nhận được xác minh bằng truy vấn sự kiện thực tế.

## 4. Cài đặt và cấu hình CloudWatch Agent

### 4.1. Cài đặt Agent

Agent được cài bằng gói DEB dành cho Ubuntu amd64 trên Sensor. Sau khi cài đặt, phiên bản Agent được xác nhận là `1.300075.0b2061`.

Lệnh triển khai tham khảo để lặp lại việc cài đặt (chỉ chạy nếu Agent chưa có; kết quả thực nghiệm sử dụng phiên bản đã nêu):

```bash
# Sensor – Ubuntu amd64
curl -fL --output /tmp/amazon-cloudwatch-agent.deb \
    https://amazoncloudwatch-agent.s3.amazonaws.com/ubuntu/amd64/latest/amazon-cloudwatch-agent.deb
sudo dpkg -i /tmp/amazon-cloudwatch-agent.deb
sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a status
```

Gói latest có thể khác phiên bản thực nghiệm; kiểm tra phiên bản sau cài đặt và không mặc định hai lần triển khai dùng cùng bản Agent.

### 4.2. Xử lý lỗi Permission denied

Ban đầu Agent không đọc được `eve.json` mặc dù bản thân file có quyền đọc cho other. Kết quả kiểm tra:

```bash
id cwagent
namei -l /var/log/suricata/eve.json
sudo -u cwagent test -r /var/log/suricata/eve.json && echo PASS || echo FAIL
```

Thư mục `/var/log/suricata` có owner/group là suricata/suricata, mode 770. Tài khoản cwagent không thuộc group suricata tại thời điểm kiểm tra, vì vậy không có quyền truy cập qua thư mục. Khi chạy jq bằng cwagent, hệ thống trả về `Permission denied`.

Giải pháp được triển khai là ACL cho riêng user cwagent:

```bash
sudo apt-get update
sudo apt-get install -y acl

sudo setfacl -m u:cwagent:rx /var/log/suricata
sudo setfacl -m u:cwagent:r-- /var/log/suricata/eve.json
sudo getfacl -p /var/log/suricata /var/log/suricata/eve.json
```

Kết quả ACL:

| Đối tượng | ACL của cwagent | Mask | Ý nghĩa |
| --- | --- | --- | --- |
| /var/log/suricata | r-x | rwx | Đọc danh sách và truy cập qua thư mục; không cấp quyền ghi |
| /var/log/suricata/eve.json | r-- | r-- | Cho phép đọc file; không cấp quyền ghi |

Owner và group của hai đối tượng vẫn là suricata/suricata. Không sử dụng chmod 777 hoặc chạy CloudWatch Agent bằng root để giải quyết lỗi.

Kiểm tra quyền và khả năng đọc:

```bash
sudo -u cwagent test -r /var/log/suricata/eve.json && echo "PASS: cwagent can read eve.json"
sudo -u cwagent test ! -w /var/log/suricata/eve.json && echo "PASS: cwagent cannot modify eve.json"
sudo -u cwagent test ! -w /var/log/suricata && echo "PASS: cwagent cannot write to log directory"
sudo -u cwagent jq -c 'select(.event_type == "alert")' /var/log/suricata/eve.json | tail -n 1
```

Khả năng đọc đã được xác minh bằng lệnh test -r và jq trả về JSON thực tế. ACL cho thấy quyền ghi không được cấp cho cwagent; hai lệnh kiểm tra không ghi ở trên dùng để xác minh độc lập. Ảnh 09c có trong danh mục bằng chứng nhưng nội dung của hai dòng PASS không được xác nhận lại từ ảnh tại thời điểm tổng hợp tài liệu.

Lưu ý: ACL đã được kiểm tra sau reboot với file hiện tại. Chưa mô phỏng việc log rotation tạo file mới với quyền hoặc ACL khác, do đó chưa kết luận quyền này sẽ luôn duy trì trong mọi lần rotation.

### 4.3. Kiểm tra dữ liệu nguồn và bộ lọc

Trước khi kích hoạt Agent, kiểm tra số alert bằng hai phương pháp:

```bash
sudo jq -r 'select(.event_type == "alert") | 1' /var/log/suricata/eve.json | wc -l
sudo grep -Ec '"event_type"[[:space:]]*:[[:space:]]*"alert"' /var/log/suricata/eve.json
```

Cả jq và regex đều trả về 70 tại thời điểm kiểm tra ban đầu. Đây là số lượng trước các lần kiểm thử tiếp theo, không phải tổng 74 trong khoảng lịch sử được thống kê ở mục 8.

### 4.4. File cấu hình Agent

Nội dung cấu hình sử dụng trong thực nghiệm:

```json
{
    "agent": {
        "region": "us-east-1",
        "run_as_user": "cwagent",
        "debug": false
    },
    "logs": {
        "logs_collected": {
            "files": {
                "collect_list": [
                    {
                        "file_path": "/var/log/suricata/eve.json",
                        "log_group_name": "/aws/lab/suricata-ids/alerts",
                        "log_stream_name": "suricata-sensor-{instance_id}",
                        "timestamp_format": "%Y-%m-%dT%H:%M:%S.%f%z",
                        "timezone": "UTC",
                        "filters": [
                            {
                                "type": "include",
                                "expression": "\"event_type\"[[:space:]]*:[[:space:]]*\"alert\""
                            }
                        ]
                    }
                ]
            }
        },
        "force_flush_interval": 5
    }
}
```

| Tham số | Mục đích |
| --- | --- |
| run_as_user | Chạy Agent bằng cwagent |
| region | Gửi log về Region us-east-1 |
| file_path | Đọc EVE JSON do Suricata ghi |
| log_group_name | Chỉ định Log Group |
| log_stream_name | Gắn log với EC2 instance |
| timestamp_format | Đọc timestamp có phần giây lẻ và offset UTC từ EVE JSON |
| filters / include | Chỉ chuyển bản ghi có trường event_type mang giá trị alert theo regex |
| force_flush_interval | Thiết lập chu kỳ flush 5 giây trong cấu hình; không phải giới hạn tuyệt đối của độ trễ |
| retention | Không ghi đè retention đã thiết lập ở Log Group |

Không khai báo dữ liệu metrics trong cấu hình log-only này. Bộ lọc regex chấp nhận khoảng trắng quanh dấu hai chấm và đã được đối chiếu bằng số liệu thực nghiệm.

### 4.5. Kiểm tra và đồng bộ cấu hình với repository

File cấu hình trên Sensor có kích thước 941 bytes. Kiểm tra JSON hợp lệ và SHA256:

```bash
sudo jq empty /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json
sudo sha256sum /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json
```

Trên Windows PowerShell:

```powershell
Get-Item .\sensor\cloudwatch-agent-config.json | Select-Object Name, Length
Get-Content .\sensor\cloudwatch-agent-config.json -Raw | ConvertFrom-Json
Get-FileHash .\sensor\cloudwatch-agent-config.json -Algorithm SHA256
```

Hai file đều có kích thước 941 bytes và cùng SHA256:

```text
debff501081ed5bc9fd53cc004bad8479411d191934d0b3da5cc64bd661d3ef9
```

Bản sao trong repo được đồng bộ theo bytes bằng Base64. So sánh hash không phân biệt chữ hoa/thường ở chuỗi biểu diễn hexadecimal. Ví dụ, khi cần xuất lại:

```bash
# Chạy trên Sensor, không chạy trong Windows PowerShell
sudo base64 -w 0 /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json; echo
```

```powershell
# Windows – chỉ dùng khi cần đồng bộ lại file cấu hình
$b64 = Read-Host "Paste Base64 configuration"
$path = Join-Path (Get-Location) 'sensor\cloudwatch-agent-config.json'
[System.IO.File]::WriteAllBytes($path, [Convert]::FromBase64String($b64))
Get-FileHash $path -Algorithm SHA256
```

Không ghi đè file cấu hình đang khớp hash nếu không có thay đổi chủ đích. Khi chỉnh nội dung hoặc định dạng file, hash có thể thay đổi.

## 5. Khởi động và kiểm tra Agent

### 5.1. Nạp cấu hình

```bash
sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl \
    -a fetch-config -m ec2 \
    -c file:/opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json
```

Cả hai giai đoạn validation đều thành công. Lệnh trên lần đầu không có tham số -s nên trạng thái Agent lúc đó là stopped, dù configstatus là configured.

Khởi động Agent bằng cấu hình đã được xác minh:

```bash
sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl \
    -a fetch-config -m ec2 \
    -c file:/opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json -s
```

```bash
sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a status
sudo systemctl status amazon-cloudwatch-agent --no-pager -n 15
PID=$(systemctl show -p MainPID --value amazon-cloudwatch-agent)
ps -o user,group,pid,comm -p "$PID"
sudo systemctl is-active suricata suricata-health amazon-cloudwatch-agent
sudo tail -n 50 /opt/aws/amazon-cloudwatch-agent/logs/amazon-cloudwatch-agent.log
```

Kết quả thực tế:

- Thời điểm Agent khởi động: 14:57:06 UTC ngày 23/12/2026 (ctl status).
- status: running; configstatus: configured.
- systemd: active (running), enabled.
- Runtime process: user/group cwagent/cwagent, PID 2156 ở thời điểm kiểm tra.
- Suricata, Suricata Health và CloudWatch Agent đều active.
- Runtime log xác nhận Agent đang chuyển log file EVE JSON sang Log Group/Stream cấu hình.
- Có thông báo retry lúc khởi động; kết quả CloudWatch sau đó xác nhận việc chuyển tiếp thành công. Không dùng riêng trạng thái running làm bằng chứng đã gửi log.

### 5.2. Kiểm tra Log Stream trên CloudWatch

```powershell
aws logs describe-log-streams `
    --region us-east-1 `
    --log-group-name "/aws/lab/suricata-ids/alerts" `
    --query "logStreams[].{Name:logStreamName,LastEvent:lastEventTimestamp}" `
    --output table --no-cli-pager
```

Log stream `suricata-sensor-i-0818a0f51591b1f47` đã được tạo. Khi mở CloudWatch Console, các bản ghi alert dạng JSON xuất hiện trong stream. Dữ liệu có các trường timestamp, flow_id, IP, port, signature, severity và thông tin nguồn VXLAN.

## 6. Kiểm thử End-to-End trước reboot

### 6.1. Phương pháp kiểm thử

Thực hiện từ EC2 Client 10.20.1.10 đến Web Server 10.20.1.20 bằng HTTP trong mạng lab.

- Negative Test: truy cập normal.txt, response service healthy, mong đợi 0 cảnh báo SID 2100498.
- Positive Test: truy cập positive.txt, response mô phỏng uid=0(root), mong đợi mỗi kết nối có 1 cảnh báo SID 2100498.
- Signature kiểm thử: GPL ATTACK_RESPONSE id check returned root, SID 2100498.

Chuỗi uid=0(root) là nội dung kiểm thử có sẵn trên Web Server, không phải bằng chứng máy bị chiếm quyền root. Signature phát hiện nội dung mô phỏng trong response; các cảnh báo không chứng minh Suricata đã chặn kết nối.

Lệnh chạy trên Client; sử dụng Run ID mới mỗi lần thực hiện:

```bash
RUN=$(date -u +%Y%m%dT%H%M%SZ)
date -u
hostname
echo "Test Run ID: $RUN"

curl -sS --max-time 10 \
    -w '\nHTTP: %{http_code} | Source port: %{local_port}\n' \
    "http://10.20.1.20/normal.txt?week3-cw-e2e=$RUN-negative"

for i in 1 2 3; do
    printf '\nPositive Test %02d\n' "$i"
    curl -sS --max-time 10 \
        -w '\nHTTP: %{http_code} | Source port: %{local_port}\n' \
        "http://10.20.1.20/positive.txt?week3-cw-e2e=$RUN-positive-$i"
    sleep 2
done
date -u
```

### 6.2. Kết quả lần kiểm thử thực tế

Run ID: **20261223T151823Z**; kết thúc lúc 15:19:01 UTC.

| Test | Client port | HTTP | Flow ID (local) | SID 2100498 local | SID 2100498 CloudWatch |
| --- | ---: | ---: | --- | ---: | ---: |
| Negative | 36108 | 200 | Chưa xác minh | 0 | 0 |
| Positive 01 | 39566 | 200 | 2131703327476758 | 1 | 1 |
| Positive 02 | 39576 | 200 | 485541357357622 | 1 | 1 |
| Positive 03 | 60268 | 200 | 1081768727617687 | 1 | 1 |

Ba Positive HTTP events đều có pkt_src = vxlan encapsulation. Flow ID của cảnh báo khớp với Flow ID của HTTP event. Do signature kiểm thử phát hiện HTTP response, src_ip/src_port trong alert là 10.20.1.20:80, còn dest_ip/dest_port là 10.20.1.10 và cổng nguồn của Client.

| Test | Timestamp alert (UTC) |
| --- | --- |
| Positive 01 | 2026-12-23T15:18:55.301002+0000 |
| Positive 02 | 2026-12-23T15:18:57.313733+0000 |
| Positive 03 | 2026-12-23T15:18:59.318144+0000 |

Ví dụ truy vấn local trên Sensor cho lần kiểm thử này:

```bash
sudo jq -r '
select(.event_type == "http" and
       ((.http.url // "") | contains("week3-cw-e2e=20261223T151823Z")))
| [.timestamp, .flow_id, .src_port, .http.url, .http.status, .pkt_src]
| @tsv' /var/log/suricata/eve.json
```

Kiểm tra các alert theo port và khoảng thời gian của lần thử:

```bash
sudo jq -r --argjson ports '[36108,39566,39576,60268]' '
select(.event_type == "alert"
    and .alert.signature_id == 2100498
    and .timestamp >= "2026-12-23T15:18:00"
    and .timestamp < "2026-12-23T15:20:00"
    and .src_ip == "10.20.1.20" and .src_port == 80
    and .dest_ip == "10.20.1.10"
    and (.dest_port as $p | $ports | index($p) != null))
| [.timestamp,.flow_id,.src_ip,.src_port,.dest_ip,.dest_port,.alert.signature_id,.pkt_src]
| @tsv' /var/log/suricata/eve.json
```

### 6.3. Đối chiếu bằng AWS CLI

Trên Windows PowerShell, truy vấn CloudWatch trong cùng cửa sổ thời gian:

```powershell
$start = ([DateTimeOffset]::Parse("2026-12-23T15:18:00Z")).ToUnixTimeMilliseconds()
$end = ([DateTimeOffset]::Parse("2026-12-23T15:20:00Z")).ToUnixTimeMilliseconds()
$ports = @(36108,39566,39576,60268)

$raw = aws logs filter-log-events `
    --region us-east-1 `
    --log-group-name "/aws/lab/suricata-ids/alerts" `
    --log-stream-names "suricata-sensor-i-0818a0f51591b1f47" `
    --start-time $start --end-time $end `
    --filter-pattern '{ $.alert.signature_id = 2100498 }' `
    --output json --no-cli-pager

$result = ($raw -join "`n") | ConvertFrom-Json
$cwAlerts = @(
    $result.events | ForEach-Object { $_.message | ConvertFrom-Json } |
        Where-Object {
            $_.event_type -eq "alert" -and
            $_.alert.signature_id -eq 2100498 -and
            $_.src_ip -eq "10.20.1.20" -and $_.src_port -eq 80 -and
            $_.dest_ip -eq "10.20.1.10" -and $_.dest_port -in $ports
        }
)
$cwAlerts | Select-Object timestamp, flow_id, dest_port,
    @{Name="SID";Expression={$_.alert.signature_id}}, pkt_src |
    Format-Table -AutoSize
```

Kết quả CLI trả đúng ba cảnh báo mới tương ứng. Tổng số cảnh báo SID mục tiêu theo các port lần lượt là 0, 1, 1, 1.

Đánh giá: ba Positive Tests đạt kiểm thử End-to-End và đều được chuyển tới CloudWatch. Negative Test trước reboot trả HTTP 200, không tìm thấy alert SID mục tiêu, nhưng truy vấn HTTP ban đầu không tìm thấy HTTP event tương ứng trên Sensor. Danh mục có ảnh phân tích Negative flow 23a, tuy nhiên nội dung ảnh chưa được đối chiếu lại khi lập tài liệu này; vì vậy không dùng lần thử này làm bằng chứng Negative flow đã được quan sát đầy đủ. Hạn chế được xử lý bằng lần kiểm thử sau reboot ở mục 9.

## 7. Phân tích CloudWatch Logs Insights

Mở CloudWatch Log Analytics / Logs Insights QL, chọn đúng Log Group và khoảng thời gian UTC. Trong giao diện Log Analytics, giữ dòng SOURCE do console tạo, chỉ thay nội dung truy vấn phía dưới.

### 7.1. Đối chiếu cảnh báo trước reboot

Khoảng thời gian: 23/12/2026, 15:18:00–15:20:00 UTC.

```sql
fields @timestamp, flow_id, src_ip, dest_ip, dest_port,
       alert.signature_id, alert.signature, pkt_src
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| filter alert.signature_id = 2100498
| filter flow_id in [
    2131703327476758,
    485541357357622,
    1081768727617687
]
| sort @timestamp asc
| limit 20
```

Kết quả: 3/3 bản ghi phù hợp. Thống kê theo Flow ID:

```sql
fields flow_id, dest_port, alert.signature_id
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| filter alert.signature_id = 2100498
| filter flow_id in [
    2131703327476758,
    485541357357622,
    1081768727617687
]
| stats count(*) as alert_count by flow_id, dest_port
| sort dest_port asc
```

Mỗi Positive Flow có đúng một alert.

### 7.2. Đo độ trễ tiếp nhận log

Độ trễ được đo bằng hiệu giữa thời điểm CloudWatch nhận bản ghi và timestamp sự kiện, tính theo mili giây:

```text
ingestion_delay_ms = toMillis(@ingestionTime) - toMillis(@timestamp)
```

```sql
fields @timestamp, @ingestionTime, flow_id, dest_port,
       (toMillis(@ingestionTime) - toMillis(@timestamp)) as ingestion_delay_ms
| filter event_type = "alert"
| filter alert.signature_id = 2100498
| filter flow_id in [
    2131703327476758,
    485541357357622,
    1081768727617687
]
| sort @timestamp asc
```

Truy vấn thống kê tổng hợp:

```sql
fields (toMillis(@ingestionTime) - toMillis(@timestamp)) as delay_ms
| filter event_type = "alert"
| filter alert.signature_id = 2100498
| filter flow_id in [
    2131703327476758,
    485541357357622,
    1081768727617687
]
| stats count(*) as total_alerts,
        min(delay_ms) as min_delay_ms,
        max(delay_ms) as max_delay_ms,
        avg(delay_ms) as avg_delay_ms
```

| Test | Độ trễ (ms) |
| --- | ---: |
| Positive 01 | 5168 |
| Positive 02 | 3156 |
| Positive 03 | 1151 |
| Nhỏ nhất | 1151 |
| Lớn nhất | 5168 |
| Trung bình | 3158,33 |

Trung bình khoảng 3,158 giây. Các bản ghi có thời điểm ingestion gần nhau, phù hợp với khả năng gửi theo lô của cấu hình flush 5 giây. Kết quả chưa chứng minh chu kỳ flush là nguyên nhân duy nhất; độ trễ còn phụ thuộc vào xử lý log, kết nối và đồng hồ hệ thống. Đây là độ trễ tiếp nhận log, không phải thời gian thực thi query, thời gian phát hiện trên đường truyền hay độ trễ CloudWatch Alarm.

## 8. Đánh giá Alert-only Filtering

### 8.1. Thống kê log local

Khoảng thời gian cố định: 17/12/2026 00:00:00 đến trước 23/12/2026 15:20:00 UTC.

```bash
sudo jq -r '
select(.timestamp >= "2026-12-17T00:00:00"
   and .timestamp < "2026-12-23T15:20:00") | .event_type
' /var/log/suricata/eve.json | sort | uniq -c | sort -nr
```

| Loại sự kiện | Số bản ghi local |
| --- | ---: |
| stats | 4285 |
| flow | 148 |
| alert | 74 |
| http | 62 |
| fileinfo | 62 |
| anomaly | 1 |
| **Tổng** | **4632** |

### 8.2. Thống kê CloudWatch

Sử dụng cùng khoảng thời gian trên và cùng Log Stream:

```sql
fields event_type
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| stats count(*) as event_count by event_type
| sort event_count desc
```

Kết quả: 74 bản ghi, tất cả là alert. Không thấy stats, flow, http, fileinfo hoặc anomaly trong stream ở khoảng truy vấn này.

- Số bản ghi không gửi lên trong phạm vi đối chiếu: 4632 - 74 = **4558**.
- Tỷ lệ bản ghi giảm: 4558 / 4632 × 100 = **98,40%**.
- Tỷ lệ bản ghi alert giữ lại: 74 / 4632 × 100 = **1,60%**.
- Số alert local và CloudWatch khớp về tổng số: **74/74**.

Bộ lọc giảm số lượng bản ghi gửi lên, không xóa các sự kiện non-alert trong file local. Tỷ lệ 98,40% là tỷ lệ giảm số bản ghi, không phải tỷ lệ giảm bytes, dung lượng lưu trữ hay chi phí AWS đã đo được.

### 8.3. Đối chiếu từng nhóm signature

Thống kê trên Sensor:

```bash
sudo jq -r '
select(.event_type == "alert"
    and .timestamp >= "2026-12-17T00:00:00"
    and .timestamp < "2026-12-23T15:20:00")
| .alert.signature_id
' /var/log/suricata/eve.json | sort | uniq -c | sort -nr
```

Truy vấn CloudWatch:

```sql
fields alert.signature_id, alert.signature
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| stats count(*) as alert_count by alert.signature_id, alert.signature
| sort alert_count desc
```

| SID | Số alert local | CloudWatch | Kết quả |
| --- | ---: | ---: | --- |
| 2100498 | 61 | 61 | Khớp |
| 2210010 | 6 | 6 | Khớp |
| 2210044 | 5 | 5 | Khớp |
| 2221010 | 1 | 1 | Khớp |
| 2002825 | 1 | 1 | Khớp |
| **Tổng** | **74** | **74** | **Khớp** |

SID 2100498 chiếm 61/74 alert, phù hợp với việc lặp lại payload kiểm thử trong lab. Đây là thống kê theo signature và số bản ghi, không phải số cuộc tấn công thực tế hay xác nhận tính toàn vẹn từng bản ghi.

## 9. Kiểm thử khả năng phục hồi sau reboot

### 9.1. Kiểm tra trước và sau reboot

Trước reboot, kiểm tra status, cấu hình và ACL. Chỉ reboot Sensor; không terminate instance, reboot Client hoặc Web Server trong lần thử này.

```bash
date -u
hostname
uptime
who -b
cat /proc/sys/kernel/random/boot_id
sudo systemctl is-enabled suricata suricata-health amazon-cloudwatch-agent
sudo systemctl is-active suricata suricata-health amazon-cloudwatch-agent
sudo sha256sum /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json
sudo getfacl -p /var/log/suricata /var/log/suricata/eve.json
sudo -u cwagent test -r /var/log/suricata/eve.json && echo "PASS: cwagent can read eve.json"
```

Thực hiện reboot trong lần kiểm thử đã ghi nhận:

```bash
sudo reboot
```

Sau khi kết nối lại bằng Session Manager, chạy các lệnh trạng thái bên trên, kết hợp:

```bash
sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a status
sudo suricatasc -c iface-list
sudo suricatasc -c capture-mode
sudo suricatasc -c ruleset-stats
curl -i http://127.0.0.1:8081/health
```

| Tiêu chí | Kết quả thực tế sau reboot |
| --- | --- |
| Thời điểm system boot | 23/12/2026, 16:09 UTC |
| Boot ID | 040016a4-2b0b-46ff-b248-4f5a967e376f |
| Suricata | enabled, active |
| Suricata Health | enabled, active |
| CloudWatch Agent | enabled, active, running, configured |
| Agent starttime | 2026-12-23T16:09:52+00:00 |
| ACL thư mục và file hiện tại | Không thay đổi |
| Đọc file từ cwagent | PASS |
| SHA256 file cấu hình | Không thay đổi (debff501…d3ef9) |
| Interface | ens5 |
| Capture mode | AF_PACKET_DEV |
| Rules loaded | 53766 |
| Rules failed / skipped | 0 / 0 |
| Health endpoint | HTTP 200, status healthy, suricata active |

Các ảnh trạng thái sau reboot cho thấy dịch vụ đã tự khởi động, không cần nạp lại cấu hình Agent thủ công trong lần thử này.

### 9.2. Tạo lưu lượng mới sau reboot

Chạy trên Client, sử dụng query string riêng để phân biệt với lần kiểm thử trước:

```bash
RUN=$(date -u +%Y%m%dT%H%M%SZ)
date -u
hostname
echo "Post-Reboot Test Run ID: $RUN"

curl -sS --max-time 10 \
    -w '\nHTTP: %{http_code} | Source port: %{local_port}\n' \
    "http://10.20.1.20/normal.txt?week3-cw-reboot=$RUN-negative"

for i in 1 2 3; do
    printf '\nPost-Reboot Positive Test %02d\n' "$i"
    curl -sS --max-time 10 \
        -w '\nHTTP: %{http_code} | Source port: %{local_port}\n' \
        "http://10.20.1.20/positive.txt?week3-cw-reboot=$RUN-positive-$i"
    sleep 2
done
date -u
```

Run ID thực tế: **20261223T161946Z**; kết thúc lúc **16:20:26 UTC**.

### 9.3. Xác minh HTTP event và alert local

```bash
sudo jq -r '
select(.event_type == "http"
    and ((.http.url // "") | contains("week3-cw-reboot=20261223T161946Z")))
| [.timestamp,.flow_id,.src_port,.http.url,.http.status,.pkt_src]
| @tsv' /var/log/suricata/eve.json
```

Kết quả thu được bốn HTTP events, tất cả HTTP 200 và pkt_src = vxlan encapsulation.

```bash
sudo jq -r --argjson ports '[41988,48202,48206,48208]' '
select(.event_type == "alert"
    and .alert.signature_id == 2100498
    and .timestamp >= "2026-12-23T16:19:46"
    and .timestamp < "2026-12-23T16:22:00"
    and .src_ip == "10.20.1.20" and .src_port == 80
    and .dest_ip == "10.20.1.10"
    and (.dest_port as $p | $ports | index($p) != null))
| [.timestamp,.flow_id,.src_ip,.src_port,.dest_ip,.dest_port,.alert.signature_id,.pkt_src]
| @tsv' /var/log/suricata/eve.json
```

Kết quả chi tiết:

| Test | Client port | Flow ID | HTTP events | HTTP status | Alert mong đợi | Alert local |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| Negative | 41988 | 513446587155817 | 1 | 200 | 0 | 0 |
| Positive 01 | 48202 | 440031992968096 | 1 | 200 | 1 | 1 |
| Positive 02 | 48206 | 1035050856206670 | 1 | 200 | 1 | 1 |
| Positive 03 | 48208 | 1631212399555847 | 1 | 200 | 1 | 1 |

Ba timestamp alert lần lượt là 16:20:09.299545, 16:20:11.307109, 16:20:13.314725 UTC.

Lệnh tổng hợp (đối chiếu cả HTTP event, status và flow ID; dùng jq -s cho file log nhỏ của lab):

```bash
sudo jq -s '
. as $events
| [
    {test:"Negative",port:41988,expected:0},
    {test:"Positive 01",port:48202,expected:1},
    {test:"Positive 02",port:48206,expected:1},
    {test:"Positive 03",port:48208,expected:1}
]
| map(. as $test
    | ($events | map(select(
        .event_type == "http" and .src_ip == "10.20.1.10"
        and .dest_ip == "10.20.1.20" and .dest_port == 80
        and .src_port == $test.port
        and ((.http.url // "") | contains("week3-cw-reboot=20261223T161946Z"))
      ))) as $http
    | ($events | map(select(
        .event_type == "alert" and .alert.signature_id == 2100498
        and .timestamp >= "2026-12-23T16:19:46"
        and .timestamp < "2026-12-23T16:22:00"
        and .src_ip == "10.20.1.20" and .src_port == 80
        and .dest_ip == "10.20.1.10" and .dest_port == $test.port
      ))) as $alerts
    | {
        test:$test.test, port:$test.port,
        http_events:($http|length), http_status:($http|map(.http.status)),
        flow_ids:($http|map(.flow_id)), expected_alerts:$test.expected,
        actual_alerts:($alerts|length),
        result:(if ($alerts|length) != $test.expected then "FAIL"
                elif ($http|length) != 1 then "HTTP NOT VERIFIED"
                elif $http[0].http.status != 200 then "FAIL"
                elif any($alerts[]; .flow_id != $http[0].flow_id) then "FLOW MISMATCH"
                else "PASS" end)
      })
' /var/log/suricata/eve.json
```

Kết quả tổng hợp: 4/4 PASS. Khác với lần kiểm thử trước, Negative HTTP event đã được ghi nhận đầy đủ, có flow ID riêng và không phát sinh SID 2100498.

### 9.4. Xác minh CloudWatch sau reboot

Sử dụng khoảng thời gian 23/12/2026, 16:19:46–16:22:00 UTC.

```sql
fields @timestamp, flow_id, src_ip, src_port,
       dest_ip, dest_port, alert.signature_id, alert.signature, pkt_src
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| filter alert.signature_id = 2100498
| filter flow_id in [
    513446587155817,
    440031992968096,
    1035050856206670,
    1631212399555847
]
| sort @timestamp asc
| limit 20
```

Kết quả: 3/3 matched. Không có alert SID mục tiêu của Negative Flow.

```sql
fields flow_id, dest_port, alert.signature_id
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| filter alert.signature_id = 2100498
| filter flow_id in [
    513446587155817,
    440031992968096,
    1035050856206670,
    1631212399555847
]
| stats count(*) as alert_count by flow_id, dest_port
| sort dest_port asc
```

| Test | Alert local | CloudWatch | Kết quả |
| --- | ---: | ---: | --- |
| Negative | 0 | 0 | PASS |
| Positive 01 | 1 | 1 | PASS |
| Positive 02 | 1 | 1 | PASS |
| Positive 03 | 1 | 1 | PASS |
| **Tổng** | **3** | **3** | **4/4 test PASS** |

Tỷ lệ phát hiện trên mẫu Positive: 3/3. Tỷ lệ chuyển tiếp Positive Alerts: 3/3. Trong bốn mẫu thử không thấy false positive hoặc false negative đối với signature mục tiêu. Không suy rộng các tỷ lệ này cho toàn bộ ruleset hoặc mọi loại lưu lượng.

### 9.5. Độ trễ sau reboot

```sql
fields @timestamp, @ingestionTime, flow_id, dest_port,
       (toMillis(@ingestionTime) - toMillis(@timestamp)) as ingestion_delay_ms
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| filter alert.signature_id = 2100498
| filter flow_id in [
    440031992968096,
    1035050856206670,
    1631212399555847
]
| sort @timestamp asc
```

| Test | Trước reboot (ms) | Sau reboot (ms) | Chênh lệch sau - trước (ms) |
| --- | ---: | ---: | ---: |
| Positive 01 | 5168 | 5140 | -28 |
| Positive 02 | 3156 | 3132 | -24 |
| Positive 03 | 1151 | 1125 | -26 |
| Nhỏ nhất | 1151 | 1125 | -26 |
| Lớn nhất | 5168 | 5140 | -28 |
| Trung bình | 3158,33 | 3132,33 | -26 |

Độ trễ trung bình sau reboot khoảng 3,132 giây, chênh lệch -26 ms (khoảng -0,82%) so với trước reboot. Mỗi lần chỉ có ba mẫu, nên nhận xét phù hợp là độ trễ quan sát được tương đối ổn định, không đủ dữ liệu để khẳng định reboot cải thiện hiệu năng.

### 9.6. Kiểm tra bộ lọc và dữ liệu lịch sử sau reboot

Dùng lại truy vấn thống kê event_type ở mục 8.2 cho hai cửa sổ thời gian riêng biệt:

| Khoảng thời gian UTC | Kết quả |
| --- | --- |
| 23/12/2026 16:19:46–16:22:00 | 3 alert; không thấy loại event khác trong stream |
| 17/12/2026 00:00:00–23/12/2026 15:20:00 | 74 alert, không đổi so với trước reboot |

Kết quả 74 trước và sau reboot cho thấy số lượng bản ghi lịch sử không tăng trong phạm vi đã kiểm tra. Đây là bằng chứng không quan sát thấy việc gửi lại log làm tăng tổng số bản ghi lịch sử, không phải phép chứng minh tuyệt đối rằng từng bản ghi không trùng hay không mất.

## 10. Tổng hợp đánh giá

| Tiêu chí | Kết quả quan sát được | Đánh giá |
| --- | --- | --- |
| Agent đọc EVE JSON | cwagent đọc thành công | PASS |
| Cấu hình local và Git | 941 bytes, SHA256 giống nhau | PASS |
| Agent chạy không bằng root | ps xác nhận user cwagent | PASS |
| Alert-only filter | 74 alert trên 4632 sự kiện local; CloudWatch chỉ có alert trong khoảng lịch sử | PASS |
| So sánh theo signature | 5 nhóm SID đều có count khớp | PASS |
| End-to-End trước reboot | 3/3 Positive; Negative chưa xác minh HTTP local | PASS cho Positive |
| Độ trễ trước reboot | 3158,33 ms trung bình, n=3 | Đã đo |
| Ba dịch vụ tự khởi động | 3/3 enabled và active | PASS |
| ACL và cấu hình sau reboot | Không thay đổi trên file hiện tại | PASS |
| End-to-End sau reboot | 4/4 test PASS cho SID 2100498 | PASS |
| Độ trễ sau reboot | 3132,33 ms trung bình, n=3 | Đã đo |
| Count log lịch sử | 74 trước và 74 sau reboot | PASS về số lượng |

## 11. Vấn đề phát sinh và cách xử lý

| Vấn đề | Nguyên nhân / quan sát | Cách xử lý |
| --- | --- | --- |
| cwagent không đọc được eve.json | Không có quyền traverse thư mục suricata | Cài acl; thêm ACL r-x cho thư mục, r-- cho file |
| setfacl/getfacl không tồn tại | Gói acl chưa được cài xong | Chạy apt-get install -y acl riêng, kiểm tra command -v |
| JSON repo ban đầu chưa có nội dung | Bước sao chép Base64 chưa ghi bytes ra file | Giải mã bằng WriteAllBytes, kiểm tra kích thước/hash |
| Lệnh sudo chạy trong Windows PowerShell | Nhầm môi trường Linux và Windows | Chạy sudo/base64 trên Sensor; dùng PowerShell cho giải mã và AWS CLI |
| Agent stopped nhưng configured | Fetch config không kèm -s | Nạp lại với -s, kiểm tra ctl và systemd |
| Negative HTTP event trước reboot không tìm thấy | Chưa đủ dữ liệu để xác nhận flow | Lặp lại bằng Run ID riêng sau reboot và đối chiếu 4 flow theo HTTP event/SID |
| Logs Insights báo chưa chọn log group | SOURCE trống / query scope chưa chọn log group | Chọn lại đúng /aws/lab/suricata-ids/alerts rồi Run |
| Truy vấn kiểm tra log lịch sử trả về 3 | Vẫn chọn khoảng thời gian lần test mới | Đổi sang cửa sổ 17/12 00:00–23/12 15:20 UTC, kết quả 74 |

## 12. Danh sách bằng chứng

Thư mục ảnh: [evidence/week-03/cloudwatch-integration/screenshots/](../../evidence/week-03/cloudwatch-integration/screenshots/).

Bảng dùng mã tiền tố ảnh và nội dung tương ứng để vẫn tra cứu được khi phần mở rộng PNG/WebP hoặc tên phụ được chuẩn hóa. Danh sách PowerShell trước chuẩn hóa ghi nhận 56 file; không mặc định số lượng này là số ảnh độc lập sau đổi tên.

| Ảnh | Nội dung |
| --- | --- |
| 01 | IAM instance profile của Sensor |
| 02 | Log Group trước tích hợp |
| 03 | Trạng thái Agent ban đầu |
| 04 | Alert local của Suricata |
| 05 | Kiểm tra kết nối endpoint CloudWatch |
| 06–08 | Tải gói, cài đặt và trạng thái Agent |
| 09, 09a-01 | Lỗi quyền truy cập, cài ACL |
| 09b, 09c | ACL và kiểm tra read-only (xem lưu ý mục 4.2) |
| 10 | Kiểm tra regex so với jq |
| 11–12 | Cấu hình alert và validation |
| 12a, 12b | SHA256 trên Sensor và repository |
| 13–15 | Agent running, runtime user, runtime logs |
| 16, 16a, 17, 18 | Log Stream CLI, alert CLI, console, JSON nhận được |
| 19–20 | Baseline và Client tests trước reboot |
| 21–23, 23a | HTTP events, signature alerts, tổng hợp local, phân tích Negative flow (xem mục 6.3) |
| 24–25 | CloudWatch CLI và tổng hợp số alert trước reboot |
| 26, 26a, 27 | Logs Insights query, kết quả và thống kê flow |
| 28–29 | Độ trễ từng sự kiện và tổng hợp trước reboot |
| 30–32 | Thống kê local, alert-only và signature CloudWatch |
| 33–34 | Trạng thái và ACL trước reboot |
| 35–38 | Boot ID, autostart, ACL/hash và health sau reboot |
| 39 | Client tests sau reboot |
| 40–42 | HTTP events, signature alerts và 4/4 PASS local sau reboot |
| 43–44 | CloudWatch nhận cảnh báo mới, mỗi Positive Flow có 1 alert |
| 45 | Độ trễ tiếp nhận sau reboot |
| 46 | Đối chiếu 74 cảnh báo lịch sử sau reboot |
| 46a | 3 alert-only events trong cửa sổ kiểm thử sau reboot |

File cấu hình quan trọng: [sensor/cloudwatch-agent-config.json](../../sensor/cloudwatch-agent-config.json). Các ảnh phải được lưu cùng repository khi nộp; ảnh gốc có thể chứa tài khoản lab, thông tin người học và định danh tài nguyên, cần kiểm tra phạm vi chia sẻ và không đưa access key, session token hoặc thông tin xác thực lên Git.

## 13. Hạn chế và hướng phát triển

- Chưa kiểm tra ACL khi log rotation tạo file mới; cần kiểm tra logrotate, mode file mới và quy trình duy trì quyền trước khi sử dụng dài hạn.
- Chưa thử mất kết nối CloudWatch kéo dài, Agent crash, stop/start hoặc nhiều lần reboot liên tiếp. Reboot hiện tại chứng minh khả năng phục hồi trong tình huống đã thực hiện, không chứng minh không mất log trong lúc Sensor tắt.
- Chỉ đo ba Positive Alerts ở mỗi lần thử; cần tăng cỡ mẫu, nhiều tốc độ lưu lượng và điều kiện tải để đánh giá percentile và độ tin cậy.
- So sánh tổng số 74 và số theo signature không thay cho đối chiếu toàn bộ event ID hoặc hash từng bản ghi.
- Negative HTTP event lần đầu chưa xác minh được đầy đủ; lần sau đã xác minh với cùng mục tiêu phát hiện SID 2100498.
- Chưa đo tổng bytes, chi phí CloudWatch thực tế hoặc hiệu quả của S3 lifecycle trong hạng mục này.
- Tiếp tục triển khai lưu trữ S3, tự động hóa/IaC và các thành phần giám sát/cảnh báo nếu thuộc kế hoạch tiếp theo; kiểm thử riêng rồi mới đánh dấu hoàn thành.

## 14. Kết luận

Hạng mục CloudWatch Integration đã hoàn thành phần triển khai và kiểm thử kỹ thuật trên AWS Learner Lab. CloudWatch Agent hoạt động bằng tài khoản cwagent, đọc EVE JSON của Suricata thông qua ACL và chuyển tiếp các sự kiện alert đến Log Group tập trung. Trong khoảng thời gian lịch sử được kiểm tra, CloudWatch nhận 74 alert khớp với thống kê local và năm nhóm signature; bộ lọc giúp giảm 98,40% số lượng bản ghi gửi đi.

Sau khi reboot Sensor, cả ba dịch vụ tự khởi động, ACL và SHA256 cấu hình được giữ nguyên. Bốn tình huống kiểm thử mới đều đạt yêu cầu đối với SID 2100498, ba cảnh báo Positive được chuyển đầy đủ lên CloudWatch, độ trễ trung bình quan sát được khoảng 3,132 giây. Số lượng log lịch sử vẫn là 74 khi truy vấn lại cùng phạm vi thời gian.

Kết quả cho thấy hệ thống đã đáp ứng mục tiêu phát hiện và chuyển tiếp cảnh báo tập trung trong các tình huống lab đã thực hiện, tạo nền tảng cho tích hợp lưu trữ S3 và các bước hoàn thiện sau.

## 15. Ghi nhận sử dụng AI

ChatGPT hỗ trợ giải thích và gợi ý lệnh cấu hình, xử lý lỗi quyền truy cập, truy vấn log, tổng hợp số liệu và soạn thảo tài liệu Markdown này. Các số liệu, trạng thái dịch vụ, kết quả truy vấn và ảnh bằng chứng được lấy từ các thao tác thực tế do sinh viên thực hiện trên AWS Learner Lab. Sinh viên cần rà soát tài liệu, xác nhận từng cấu hình và có thể giải thích quy trình khi báo cáo.
