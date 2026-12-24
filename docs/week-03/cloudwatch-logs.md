# Week 3 – Khai thác và phân tích cảnh báo với Amazon CloudWatch Logs

- **Môn học:** Cloud Computing đợt 2 – HK1 2026–2027.
- **Nhóm chủ đề:** Security & Compliance.
- **Sinh viên:** Nguyễn Trọng Thức – 24110349.
- **GVHD:** Huỳnh Xuân Phụng.
- **Môi trường:** AWS Learner Lab, Region `us-east-1`.
- **Thời gian thực nghiệm:** 23–24/12/2026 (UTC).

> Tài liệu tập trung vào khai thác log đã được chuyển tiếp từ Suricata đến CloudWatch, không lặp lại quy trình cài Agent. Xem [CloudWatch Integration](cloudwatch-integration.md) cho phần cài đặt, ACL, cấu hình và kiểm thử dịch vụ. Các truy vấn chính được trình bày theo kết quả thực nghiệm đã ghi nhận; các mẫu truy vấn mở rộng mới được đánh dấu riêng, chưa chạy lại trên AWS trong lần lập tài liệu này. Tất cả thời gian là UTC trừ khi ghi khác.

## Mục lục

- [1. Mục tiêu](#1-mục-tiêu)
- [2. Nguồn dữ liệu và đích CloudWatch](#2-nguồn-dữ-liệu-và-đích-cloudwatch)
- [3. Đọc và nhận dạng bản ghi alert](#3-đọc-và-nhận-dạng-bản-ghi-alert)
- [4. Chuẩn bị truy vấn Logs Insights](#4-chuẩn-bị-truy-vấn-logs-insights)
- [5. Kiểm thử và truy vấn trước reboot](#5-kiểm-thử-và-truy-vấn-trước-reboot)
- [6. Thống kê alert-only và signature](#6-thống-kê-alert-only-và-signature)
- [7. Đo độ trễ ingestion](#7-đo-độ-trễ-ingestion)
- [8. Phân tích sau reboot](#8-phân-tích-sau-reboot)
- [9. Đối chiếu Sensor – CloudWatch – S3](#9-đối-chiếu-sensor--cloudwatch--s3)
- [10. Truy vấn mở rộng phục vụ vận hành](#10-truy-vấn-mở-rộng-phục-vụ-vận-hành)
- [11. Xử lý lỗi truy vấn và giới hạn](#11-xử-lý-lỗi-truy-vấn-và-giới-hạn)
- [12. Tổng hợp kết quả và kết luận](#12-tổng-hợp-kết-quả-và-kết-luận)

## 1. Mục tiêu

- Tập trung cảnh báo của Suricata tại Log Group trên Amazon CloudWatch Logs.
- Nhận dạng và phân tích cảnh báo theo timestamp, địa chỉ IP, port, signature ID và flow ID.
- Đối chiếu alert giữa EVE JSON local và CloudWatch bằng cùng phạm vi thời gian.
- Đo tỷ lệ giảm số bản ghi nhờ alert-only filtering.
- Đo độ trễ CloudWatch ingestion trước và sau reboot Sensor.
- Phân biệt alert kỳ vọng, alert bổ sung và bản ghi có thể bị thiếu hoặc trùng.
- Kiểm chứng tính nhất quán với kênh lưu trữ Amazon S3 trong lần E2E tự động cuối.

Trong phạm vi thực nghiệm này, CloudWatch Logs và Logs Insights dùng để tra cứu, phân tích và kiểm chứng cảnh báo, chưa xác nhận đã triển khai metric filter, dashboard, CloudWatch Alarm hay SNS notification.

## 2. Nguồn dữ liệu và đích CloudWatch

### 2.1. Kiến trúc phân tích log

```mermaid
flowchart LR
    C["EC2 Client"] <-->|HTTP 80| W["EC2 Web Server"]
    W -->|Direct ENI - VXLAN 4789| S["Suricata Sensor"]
    S --> E["eve.json - tất cả event local"]
    E --> A["CloudWatch Agent - cwagent"]
    A --> F{"event_type = alert?"}
    F -->|Có| L["CloudWatch Logs"]
    F -->|Không| X["Giữ local, không gửi"]
    L --> Q["Logs Insights / AWS CLI / Boto3"]
    E --> P["Scheduler và S3 Uploader"]
    P --> B["S3 - JSONL.GZIP"]
    Q --> V["Đối chiếu alert"]
    B --> V
```

CloudWatch và S3 là hai pipeline độc lập từ cùng nguồn EVE JSON. CloudWatch không phải nguồn dữ liệu của S3 uploader. Sensor là IDS thụ động; cảnh báo không đồng nghĩa với chặn kết nối.

### 2.2. Thông số sử dụng

| Thành phần | Giá trị |
| --- | --- |
| Region | us-east-1 |
| Sensor instance | i-0818a0f51591b1f47 |
| Client / Web / Sensor | 10.20.1.10 / 10.20.1.20 / 10.20.2.20 |
| Suricata | 8.0.9 |
| Nguồn | /var/log/suricata/eve.json |
| Log Group | /aws/lab/suricata-ids/alerts |
| Log Stream | suricata-sensor-i-0818a0f51591b1f47 |
| Stream template | suricata-sensor-{instance_id} |
| Log retention | 60 ngày tại lần kiểm tra |
| CloudWatch Agent | 1.300075.0b2061 |
| Runtime user | cwagent |
| Flush interval | 5 giây |
| Event filter | event_type = alert |
| File cấu hình repo | [cloudwatch-agent-config.json](../../sensor/cloudwatch-agent-config.json) |
| Truy vấn repo | [cloudwatch-logs-insights-queries.txt](../../scripts/cloudwatch-logs-insights-queries.txt) |

![Log group trước tích hợp](../../evidence/week-03/cloudwatch-integration/screenshots/02-cloudwatch-log-group-before-integration.png)

*Hình 1. Log Group được rà soát trước khi tích hợp.*

![Log stream CloudWatch CLI](../../evidence/week-03/cloudwatch-integration/screenshots/16-cloudwatch-log-stream-cli.png)

*Hình 2. Xác minh log stream theo Sensor.*

![Log stream trên console](../../evidence/week-03/cloudwatch-integration/screenshots/17-cloudwatch-log-stream-console.png)

*Hình 3. Log stream chứa các alert đã chuyển tiếp.*

### 2.3. Phân biệt các lớp dữ liệu

| Khái niệm | Trong dự án |
| --- | --- |
| Log Group | Nhóm log tập trung, có cấu hình retention |
| Log Stream | Luồng bản ghi theo instance Sensor |
| Log Event | Một bản ghi được CloudWatch tiếp nhận |
| EVE JSON | Log gốc có các event alert, HTTP, flow, stats, fileinfo, anomaly |
| Logs Insights | Công cụ truy vấn và tổng hợp log |
| S3 object | Tệp cảnh báo nén theo cửa sổ 5 phút, lưu độc lập |

## 3. Đọc và nhận dạng bản ghi alert

### 3.1. Trường cần phân tích

| Trường | Ý nghĩa |
| --- | --- |
| timestamp | Timestamp gốc trong EVE JSON |
| @timestamp | Timestamp của CloudWatch log event; Agent được cấu hình đọc timestamp nguồn |
| @ingestionTime | Thời điểm CloudWatch tiếp nhận bản ghi |
| @message | Nội dung message của event |
| @logStream | Stream chứa bản ghi |
| event_type | Loại event, pipeline này lọc alert |
| flow_id | ID để liên kết các event trong cùng flow |
| src_ip, src_port | Địa chỉ/cổng nguồn của event |
| dest_ip, dest_port | Địa chỉ/cổng đích |
| alert.signature_id | SID của luật phát hiện |
| alert.signature | Mô tả luật |
| alert.severity | Mức severity do rule ghi nhận |
| alert.action | Hành động ghi nhận của rule |
| pkt_src | Nguồn packet nếu có trong event |

Ví dụ trích từ alert thực tế ở lần E2E cuối (chỉ một số trường, không phải bản ghi đầy đủ):

```json
{
  "timestamp": "2026-12-24T00:26:52.580269+0000",
  "flow_id": 1364709157172457,
  "event_type": "alert",
  "src_ip": "10.20.1.20",
  "dest_ip": "10.20.1.10",
  "alert": {
    "signature_id": 2100498,
    "signature": "GPL ATTACK_RESPONSE id check returned root"
  }
}
```

![CloudWatch alert event](../../evidence/week-03/cloudwatch-integration/screenshots/18-cloudwatch-received-alert-event.png)

*Hình 4. Ví dụ bản ghi cảnh báo CloudWatch nhận được.*

### 3.2. Liên kết HTTP event và alert

Signature mục tiêu SID 2100498 trong kịch bản lab khớp response mô phỏng chứa chuỗi `uid=0(root)` của tài nguyên positive.txt. Không phải bằng chứng Web Server bị chiếm quyền root.

```mermaid
sequenceDiagram
    participant C as Client 10.20.1.10
    participant W as Web 10.20.1.20:80
    participant S as Sensor
    participant CW as CloudWatch
    C->>W: HTTP GET
    W-->>C: HTTP 200 / nội dung kiểm thử
    W-->>S: Bản sao traffic qua VXLAN
    S->>S: HTTP event và alert cùng flow_id nếu được ghi nhận
    S->>CW: Chỉ gửi alert
```

HTTP event có chiều Client → Web, với src_port là port tạm của Client. Alert đối với response có thể có chiều Web → Client; khi đó dest_port trong alert chính là src_port trong HTTP request. Không dùng riêng src_ip hoặc dest_ip để kết luận đối tượng là attacker/victim. Một flow có thể có nhiều alert, vì vậy nên đối chiếu bằng timestamp, flow_id, SID và số lần xuất hiện.

## 4. Chuẩn bị truy vấn Logs Insights

### 4.1. Chọn phạm vi trên AWS Console

1. Mở Amazon CloudWatch tại Region us-east-1.
2. Vào Logs Insights hoặc giao diện Log Analytics sử dụng Logs Insights QL.
3. Chọn Log Group /aws/lab/suricata-ids/alerts.
4. Chọn khoảng thời gian tuyệt đối theo bảng bên dưới; chú ý UTC thay vì giờ Việt Nam.
5. Nếu console tạo dòng SOURCE, giữ phạm vi nguồn hợp lệ và thay nội dung query phía dưới.
6. Dán truy vấn, chọn Run và chờ kết quả hoàn tất.
7. Lưu kết quả, time range, log group, query và ảnh minh chứng.

| Phạm vi | Bắt đầu UTC | Kết thúc UTC | Mục đích |
| --- | --- | --- | --- |
| Trước reboot | 23/12 15:18:00 | 23/12 15:20:00 | 3 alert Positive |
| Lịch sử | 17/12 00:00:00 | 23/12 15:20:00 | 74 alert, thống kê event |
| Sau reboot | 23/12 16:19:46 | 23/12 16:22:00 | 4 test, 3 alert mục tiêu |
| E2E S3 | 24/12 00:25:00 | 24/12 00:30:00 | 4 alert gồm 3 mục tiêu |

Tất cả thời gian trong bảng là năm 2026; khi chuyển sang giờ Việt Nam cộng 7 giờ. Các khoảng đối chiếu local/S3 dùng [start, end). Khi sử dụng công cụ truy vấn có quy ước ranh giới khác, lọc timestamp bổ sung nếu có bản ghi ngay tại boundary. Dữ liệu lịch sử có thể hết retention khi truy vấn lại vào ngày khác.

![Logs Insights query](../../evidence/week-03/cloudwatch-integration/screenshots/26-cloudwatch-logs-insights-e2e-query.png)

*Hình 5. Truy vấn kiểm thử bằng Logs Insights.*

### 4.2. Truy vấn kiểm tra nhanh (mẫu mở rộng)

```sql
fields @timestamp, @ingestionTime, @logStream, event_type, flow_id,
       alert.signature_id, alert.signature
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| sort @timestamp desc
| limit 20
```

Dùng query này để tìm các bản ghi mới nhất trong khoảng thời gian đã chọn. Không dùng limit 20 để kết luận tổng số alert; để thống kê dùng stats count(*). Nếu trường JSON không xuất hiện, xem @message trước khi kết luận log hỏng.

## 5. Kiểm thử và truy vấn trước reboot

### 5.1. Kịch bản thực nghiệm

Run ID: `20261223T151823Z`. Client truy cập normal.txt (Negative) và positive.txt ba lần (Positive), tất cả HTTP 200. Negative dự kiến không có alert SID mục tiêu, Positive dự kiến một alert mỗi flow.

| Test | Client port | HTTP | Flow ID local | Alert local SID 2100498 | CloudWatch |
| --- | ---: | ---: | --- | ---: | ---: |
| Negative | 36108 | 200 | Chưa xác minh | 0 | 0 |
| Positive 01 | 39566 | 200 | 2131703327476758 | 1 | 1 |
| Positive 02 | 39576 | 200 | 485541357357622 | 1 | 1 |
| Positive 03 | 60268 | 200 | 1081768727617687 | 1 | 1 |

![Client test trước reboot](../../evidence/week-03/cloudwatch-integration/screenshots/20-cloudwatch-e2e-client-tests.png)

*Hình 6. Client tạo lưu lượng nội bộ.*

![Local alert summary](../../evidence/week-03/cloudwatch-integration/screenshots/23-cloudwatch-e2e-local-alert-summary.png)

*Hình 7. Tổng hợp alert local.*

### 5.2. Q01 – Truy vấn chi tiết theo flow ID và SID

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

Kết quả: ba bản ghi khớp. Timestamp gốc:

| Test | UTC |
| --- | --- |
| Positive 01 | 15:18:55.301002 |
| Positive 02 | 15:18:57.313733 |
| Positive 03 | 15:18:59.318144 |

![Logs Insights kết quả E2E](../../evidence/week-03/cloudwatch-integration/screenshots/26a-cloudwatch-logs-insights-e2e-results.png)

*Hình 8. Logs Insights nhận đủ ba alert Positive.*

### 5.3. Q02 – Đếm alert theo flow và port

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

Mỗi Positive Flow có một alert. Nếu một flow không xuất hiện trong kết quả stats, query không tự tạo nhóm có count=0; so sánh tập flow dự kiến với kết quả trả về.

![Thống kê flow](../../evidence/week-03/cloudwatch-integration/screenshots/27-cloudwatch-logs-insights-flow-statistics.png)

*Hình 9. Ba nhóm flow/port, mỗi nhóm một alert.*

### 5.4. Đối chiếu độc lập bằng AWS CLI

Chạy trên Windows PowerShell với phiên Lab còn hiệu lực:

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
if ($LASTEXITCODE -ne 0) { throw "CloudWatch query failed" }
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

Đây là truy vấn đọc, không sửa log. Kết quả thực tế: ba alert Positive, không thấy SID mục tiêu ở Negative port.

![CloudWatch summary trước reboot](../../evidence/week-03/cloudwatch-integration/screenshots/25-cloudwatch-e2e-alert-summary.png)

*Hình 10. Đối chiếu alert phía CloudWatch.*

**Đánh giá:** 3/3 Positive đạt yêu cầu; Negative trước reboot chưa có HTTP event local tương ứng được xác minh, nên không kết luận cả bốn flow đã được quan sát đầy đủ từ lần này.

## 6. Thống kê alert-only và signature

### 6.1. Thống kê tất cả event local

Khoảng lịch sử: từ 17/12/2026 00:00:00 đến trước 23/12/2026 15:20:00 UTC. Chạy trên Sensor:

```bash
sudo jq -r '
select(.timestamp >= "2026-12-17T00:00:00"
   and .timestamp < "2026-12-23T15:20:00") | .event_type
' /var/log/suricata/eve.json | sort | uniq -c | sort -nr
```

So sánh timestamp dạng chuỗi ở lệnh này phù hợp log đã ghi nhận cùng định dạng UTC. Nếu dữ liệu đa offset hoặc định dạng khác, cần parse datetime chuẩn hóa UTC.

![Thống kê event local](../../evidence/week-03/cloudwatch-integration/screenshots/30-suricata-local-alert-statistics.png)

*Hình 11. Thống kê event trong EVE JSON.*

### 6.2. Q03 – Thống kê loại event nhận trên CloudWatch

```sql
fields event_type
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| stats count(*) as event_count by event_type
| sort event_count desc
```

Không thêm filter event_type = alert trước stats, vì cần kiểm tra xem có loại event ngoài alert bị gửi lên hay không.

| Loại event | Local | CloudWatch |
| --- | ---: | ---: |
| stats | 4.285 | 0 |
| flow | 148 | 0 |
| alert | 74 | 74 |
| http | 62 | 0 |
| fileinfo | 62 | 0 |
| anomaly | 1 | 0 |
| **Tổng** | **4.632** | **74** |

- Bản ghi không gửi: 4.632 − 74 = 4.558.
- Tỷ lệ giảm số bản ghi: 4.558 / 4.632 × 100 = **98,40%**.
- Tỷ lệ event được chuyển tiếp: 74 / 4.632 × 100 = **1,60%**.
- Số alert local và CloudWatch khớp về tổng số: 74/74.

![Kiểm tra alert-only](../../evidence/week-03/cloudwatch-integration/screenshots/31-cloudwatch-alert-only-filter-verification.png)

*Hình 12. CloudWatch chỉ ghi nhận alert trong phạm vi lịch sử kiểm tra.*

Không dùng 98,40% để tuyên bố giảm chi phí AWS tương ứng. Kích thước từng bản ghi khác nhau; mức phí phụ thuộc bytes ingest, retention, query scan và các yếu tố khác.

### 6.3. Q04 – Thống kê signature ID và tên signature

```sql
fields alert.signature_id, alert.signature
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| stats count(*) as alert_count by alert.signature_id, alert.signature
| sort alert_count desc
```

Lệnh đối chiếu local:

```bash
sudo jq -r '
select(.event_type == "alert"
    and .timestamp >= "2026-12-17T00:00:00"
    and .timestamp < "2026-12-23T15:20:00")
| .alert.signature_id
' /var/log/suricata/eve.json | sort | uniq -c | sort -nr
```

| SID | Local | CloudWatch | Tỷ lệ trong 74 alert |
| --- | ---: | ---: | ---: |
| 2100498 | 61 | 61 | 82,43% |
| 2210010 | 6 | 6 | 8,11% |
| 2210044 | 5 | 5 | 6,76% |
| 2221010 | 1 | 1 | 1,35% |
| 2002825 | 1 | 1 | 1,35% |
| **Tổng** | **74** | **74** | **100%** |

![Thống kê signature](../../evidence/week-03/cloudwatch-integration/screenshots/32-cloudwatch-alert-signature-statistics.png)

*Hình 13. Đối chiếu số cảnh báo theo SID.*

SID 2100498 chiếm phần lớn do lặp lại nội dung kiểm thử trong lab. Các SID khác cũng cần giữ nguyên khi thống kê. Count theo SID không phải số cuộc tấn công; nhiều alert có thể thuộc cùng flow. Kết quả khớp count chưa chứng minh từng message giống nhau hoặc không có trường hợp mất bù bởi bản ghi trùng.

## 7. Đo độ trễ ingestion

### 7.1. Công thức và ý nghĩa

```text
ingestion_delay_ms = toMillis(@ingestionTime) - toMillis(@timestamp)
avg_delay_ms = sum(delay_ms) / count
```

Timestamp CloudWatch được Agent cấu hình đọc từ EVE JSON. Độ trễ này phản ánh chênh lệch timestamp event và thời điểm CloudWatch tiếp nhận, không đo riêng thời gian Suricata detect và không phải thời gian query thực thi. Cần chú ý sai lệch đồng hồ và timestamp parsing.

### 7.2. Q05 – Độ trễ từng alert trước reboot

Chọn thời gian 23/12/2026 15:18–15:20 UTC:

```sql
fields @timestamp, @ingestionTime, flow_id, dest_port,
       (toMillis(@ingestionTime) - toMillis(@timestamp)) as ingestion_delay_ms
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| filter alert.signature_id = 2100498
| filter flow_id in [
    2131703327476758,
    485541357357622,
    1081768727617687
]
| sort @timestamp asc
```

![Ingestion delay trước reboot](../../evidence/week-03/cloudwatch-integration/screenshots/28-cloudwatch-logs-insights-ingestion-delay.png)

*Hình 14. Đo chênh lệch ingestion theo từng alert.*

### 7.3. Q06 – Tổng hợp min/max/avg

```sql
fields (toMillis(@ingestionTime) - toMillis(@timestamp)) as delay_ms
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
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

| Mẫu | Độ trễ (ms) |
| --- | ---: |
| Positive 01 | 5.168 |
| Positive 02 | 3.156 |
| Positive 03 | 1.151 |
| Min | 1.151 |
| Max | 5.168 |
| Avg | 3.158,33 |

![Tổng hợp latency](../../evidence/week-03/cloudwatch-integration/screenshots/29-cloudwatch-logs-insights-delay-summary.png)

*Hình 15. Thống kê độ trễ trước reboot.*

Agent có force_flush_interval = 5 giây; các ingestion timestamp gần nhau phù hợp với gửi theo lô. Không có bằng chứng chỉ flush gây ra toàn bộ độ trễ. Không coi 5 giây là giới hạn tuyệt đối hoặc cam kết SLA.

## 8. Phân tích sau reboot

### 8.1. Kịch bản và flow ID mới

Run ID: `20261223T161946Z`; phạm vi 16:19:46–16:22:00 UTC. Ba service Suricata, health và Agent tự khởi động, ACL/hash cấu hình trên file hiện tại không thay đổi. Các HTTP event của bốn test đều ghi nhận HTTP 200.

| Test | Client port | Flow ID | Alert local SID 2100498 | CloudWatch |
| --- | ---: | --- | ---: | ---: |
| Negative | 41988 | 513446587155817 | 0 | 0 |
| Positive 01 | 48202 | 440031992968096 | 1 | 1 |
| Positive 02 | 48206 | 1035050856206670 | 1 | 1 |
| Positive 03 | 48208 | 1631212399555847 | 1 | 1 |

![Client test sau reboot](../../evidence/week-03/cloudwatch-integration/screenshots/39-cloudwatch-post-reboot-client-tests.png)

*Hình 16. Tạo lần kiểm thử mới với marker riêng.*

![Tổng hợp alert local sau reboot](../../evidence/week-03/cloudwatch-integration/screenshots/42-cloudwatch-post-reboot-local-alert-summary.png)

*Hình 17. Bốn test đạt yêu cầu đối với SID mục tiêu.*

### 8.2. Q07 – Xác minh alert mới và Negative flow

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

Kết quả đúng ba bản ghi Positive; không có alert SID mục tiêu của Negative, đã có HTTP event local để xác nhận flow thực sự tồn tại.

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

![CloudWatch flow statistics sau reboot](../../evidence/week-03/cloudwatch-integration/screenshots/44-cloudwatch-post-reboot-flow-statistics.png)

*Hình 18. Mỗi Positive Flow có đúng một alert.*

Tỷ lệ phát hiện Positive và chuyển tiếp alert trong bộ mẫu là 3/3. Negative không có SID mục tiêu. Bốn tình huống PASS trong phạm vi test, không suy rộng tỷ lệ false positive/false negative cho toàn bộ ruleset.

### 8.3. Q08 – Độ trễ sau reboot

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

| Mẫu | Trước reboot (ms) | Sau reboot (ms) | Chênh lệch (ms) |
| --- | ---: | ---: | ---: |
| Positive 01 | 5.168 | 5.140 | -28 |
| Positive 02 | 3.156 | 3.132 | -24 |
| Positive 03 | 1.151 | 1.125 | -26 |
| Min | 1.151 | 1.125 | -26 |
| Max | 5.168 | 5.140 | -28 |
| Avg | 3.158,33 | 3.132,33 | -26 |

![Ingestion delay sau reboot](../../evidence/week-03/cloudwatch-integration/screenshots/45-cloudwatch-post-reboot-ingestion-delay.png)

*Hình 19. So sánh độ trễ trên ba mẫu sau reboot.*

Chênh lệch trung bình -26 ms, khoảng -0,82%. Kết quả tương đối ổn định trong mẫu nhỏ; không kết luận reboot làm tăng hiệu năng hệ thống.

### 8.4. Q09 – Kiểm tra lịch sử và alert-only sau reboot

Dùng lại Q03 cùng Log Group/Stream, lần lượt chọn hai khoảng thời gian:

| Phạm vi | Kết quả |
| --- | --- |
| 23/12 16:19:46–16:22:00 | 3 alert; không thấy event khác |
| 17/12 00:00–23/12 15:20 | 74 alert như trước reboot |

![Kiểm tra lịch sử sau reboot](../../evidence/week-03/cloudwatch-integration/screenshots/46-cloudwatch-post-reboot-historical-log-verification.png)

*Hình 20. Tổng số log lịch sử giữ nguyên trong phạm vi truy vấn.*

Count không đổi là bằng chứng không quan sát việc tăng số bản ghi lịch sử, không phải phép chứng minh tuyệt đối không trùng/không mất từng message. Khi kiểm tra lại cần dùng cùng time range, tránh lấy 3 alert mới rồi so với 74 alert lịch sử.

## 9. Đối chiếu Sensor – CloudWatch – S3

### 9.1. Bối cảnh lần E2E tự động cuối

Ngày 24/12/2026, sau khi triển khai S3 Scheduler và Timer, Client gửi ba request positive.txt ở 00:26:52, 00:26:54, 00:26:56 UTC. S3 xử lý window 00:25–00:30 tại tick 00:35.

| Flow ID | SID | Timestamp gốc UTC |
| --- | --- | --- |
| 1364709157172457 | 2100498 | 00:26:52.580269 |
| 1691483927668211 | 2100498 | 00:26:54.591127 |
| 41857281236267 | 2100498 | 00:26:56.600293 |
| 1364709157172457 | 2210044 | 00:26:52.580269 |

Alert thứ tư có SID 2210044, SURICATA STREAM Packet with invalid timestamp. Cùng flow ID và timestamp với alert đầu nhưng SID khác, do đó là alert khác, không phải bằng chứng upload trùng. Chưa xác minh nguyên nhân gốc.

### 9.2. Kiểm tra CloudWatch bằng Boto3 (phương pháp đã thực hiện)

Lần kiểm tra thực tế sử dụng paginator filter_log_events với log group, log stream và khoảng UTC đúng window. Lọc JSON message theo event_type, SID và các flow ID dự kiến. Sau đó đối chiếu toàn bộ danh tính alert ở bước three-way. Mẫu đọc lại dưới đây tổng hợp cùng phương pháp, bổ sung Counter để không bỏ qua bản ghi trùng. Chưa chạy lại mẫu rút gọn này:

```bash
sudo /opt/suricata/s3-venv/bin/python - <<'PY'
import boto3
import json
from collections import Counter
from datetime import datetime, timezone

logs = boto3.client("logs", region_name="us-east-1")
start = datetime(2026, 12, 24, 0, 25, tzinfo=timezone.utc)
end = datetime(2026, 12, 24, 0, 30, tzinfo=timezone.utc)
records = Counter()

for page in logs.get_paginator("filter_log_events").paginate(
    logGroupName="/aws/lab/suricata-ids/alerts",
    logStreamNames=["suricata-sensor-i-0818a0f51591b1f47"],
    startTime=int(start.timestamp() * 1000),
    endTime=int(end.timestamp() * 1000)
):
    for item in page.get("events", []):
        event = json.loads(item["message"])
        if event.get("event_type") != "alert":
            continue
        ts = datetime.fromisoformat(event["timestamp"]).astimezone(timezone.utc)
        if start <= ts < end:
            identity = (ts.isoformat(), event["flow_id"],
                        event["alert"]["signature_id"])
            records[identity] += 1

print("Total alerts:", sum(records.values()))
for identity, count in sorted(records.items()):
    print(identity, "count:", count)
PY
```

Không bỏ qua lỗi parse JSON hoặc lỗi API để báo PASS. Khi so sánh với EVE JSON và file S3, sử dụng cùng chuẩn timestamp, cùng tiêu chí định danh và số lần xuất hiện.

![CloudWatch E2E verification](../../evidence/week-03/s3-log-storage/screenshots/91-sensor-s3-e2e-cloudwatch-verification.png)

*Hình 21. Kiểm tra ban đầu đủ ba alert SID 2100498 tại CloudWatch.*

### 9.3. Q10 – Truy vấn Logs Insights tương ứng (mẫu mở rộng)

Chọn phạm vi 24/12/2026 00:25–00:30 UTC. Không lọc riêng SID mục tiêu nếu cần xem toàn bộ alert trong window.

```sql
fields @timestamp, timestamp, flow_id, alert.signature_id, alert.signature
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| stats count(*) as occurrences by timestamp, flow_id, alert.signature_id
| sort timestamp asc
```

Kết quả kỳ vọng theo dữ liệu thực nghiệm Boto3 và three-way: bốn danh tính alert, mỗi danh tính một bản ghi. Query trên là phương thức kiểm tra bổ sung, không có ảnh thực nghiệm riêng cho query này.

### 9.4. Kết quả three-way đã xác minh

| Chỉ tiêu | Sensor | CloudWatch | S3 |
| --- | ---: | ---: | ---: |
| Tổng alert trong window | 4 | 4 | 4 |
| SID 2100498 | 3 | 3 | 3 |
| SID 2210044 | 1 | 1 | 1 |
| Đủ ba flow ID kiểm thử | Có | Có | Có |

![Kiểm tra upload tự động](../../evidence/week-03/s3-log-storage/screenshots/92-sensor-s3-e2e-automatic-upload-journal.png)

*Hình 22. Journal ghi nhận đủ bốn alert và upload tự động.*

![Đối chiếu three-way](../../evidence/week-03/s3-log-storage/screenshots/96-sensor-s3-e2e-three-way-verification.png)

*Hình 23. Kết quả PASS cho cả bốn danh tính event và dữ liệu S3.*

Object S3 nén 717 bytes từ 3.617 bytes (giảm 80,18%). SHA-256 và dữ liệu local/S3 sau giải nén khớp từng byte. CloudWatch khớp về danh tính và số lần xuất hiện, không tuyên bố message CloudWatch byte-by-byte giống S3. Một HTTP transaction chưa xuất hiện trong truy vấn local ban đầu của E2E cuối; ba alert mục tiêu vẫn được xác minh đầy đủ. Tham khảo [S3 Log Storage](s3-log-storage.md).

## 10. Truy vấn mở rộng phục vụ vận hành

Các mẫu sau là **đề xuất truy vấn**, chưa đo kết quả mới trên AWS. Luôn chọn đúng Log Group, Stream và time range. Khi áp dụng cho nhiều Sensor cần điều chỉnh filter stream. Không diễn giải kết quả thống kê như số cuộc tấn công đã xác nhận.

### 10.1. Q11 – Thống kê cảnh báo theo severity

```sql
fields @timestamp, flow_id, src_ip, dest_ip,
       alert.severity, alert.signature_id, alert.signature
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| stats count(*) as alerts by alert.severity
| sort alert.severity asc
```

Dùng để thống kê nhóm severity do rule gán, không thay thế việc điều tra ngữ cảnh. Nếu cần danh sách alert riêng lẻ theo severity, dùng fields/filter/sort thay vì stats.

### 10.2. Q12 – Thống kê cặp IP

```sql
fields src_ip, dest_ip, alert.signature_id
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| stats count(*) as alerts by src_ip, dest_ip
| sort alerts desc
| limit 20
```

Chỉ là thống kê cặp nguồn/đích theo chiều alert; không kết luận IP nguồn là máy tấn công.

### 10.3. Q13 – Số alert theo thời gian

```sql
fields @timestamp
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| stats count(*) as alerts by bin(5m)
```

Dùng biểu đồ thời gian trong Logs Insights khi kết quả hỗ trợ trực quan hóa. Các bucket 5 phút phản ánh event timestamp, không phải lịch S3 upload. Bucket không xuất hiện không tự chứng minh pipeline hoạt động bình thường hoặc bị lỗi.

### 10.4. Q14 – Phát hiện nhóm danh tính lặp cần điều tra

```sql
fields timestamp, flow_id, alert.signature_id
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| stats count(*) as occurrences by timestamp, flow_id, alert.signature_id
| filter occurrences > 1
| sort occurrences desc
```

Kết quả chỉ là ứng viên trùng theo bộ trường đang dùng. Cần đối chiếu message đầy đủ, nguồn local và nguyên nhân phát sinh; không xóa log bằng query.

### 10.5. Q15 – Quan sát ingestion delay trên phạm vi rộng hơn

```sql
fields (toMillis(@ingestionTime) - toMillis(@timestamp)) as delay_ms
| filter @logStream = "suricata-sensor-i-0818a0f51591b1f47"
| filter event_type = "alert"
| stats count(*) as samples,
        min(delay_ms) as min_delay_ms,
        max(delay_ms) as max_delay_ms,
        avg(delay_ms) as avg_delay_ms,
        pct(delay_ms, 95) as p95_delay_ms
```

P95 có ý nghĩa hơn khi có đủ mẫu và phạm vi đo đại diện. Nếu delay âm, kiểm tra clock, timestamp parsing và dữ liệu nguồn trước khi loại bỏ. Chưa có benchmark P95 cho dự án.

## 11. Xử lý lỗi truy vấn và giới hạn

### 11.1. Các vấn đề thực tế

| Hiện tượng | Chẩn đoán / xử lý |
| --- | --- |
| Query scope chưa có Log Group | Chọn đúng group và Region; không để SOURCE rỗng |
| Kết quả lịch sử chỉ có 3 alert | Kiểm tra time range; dùng phạm vi lịch sử cho kết quả 74 |
| Không thấy HTTP event trên CloudWatch | Pipeline được thiết kế alert-only; xem EVE JSON local |
| Agent chạy nhưng chưa thấy alert mới | Kiểm tra local alert, ACL, Agent logs, quyền và stream/time range |
| Một flow có nhiều alert | Thống kê theo SID và identity; không xem flow ID là khóa duy nhất |
| Query count không hiện Negative flow | stats không tạo hàng nếu không có bản ghi; đối chiếu flow local và expected set |
| Delay không đúng kỳ vọng | Kiểm tra timestamp, ingestion time và clock; flush không phải SLA |
| Không có log cũ khi truy vấn lại | Xem retention và phạm vi thực tế; không suy luận từ ảnh lịch sử |

Xem thêm [Troubleshooting](troubleshooting.md).

### 11.2. Checklist trước khi lưu evidence

- [ ] Đúng Region us-east-1, Log Group và Log Stream.
- [ ] Phạm vi thời gian UTC và Run ID khớp với log local.
- [ ] Query có filter SID khi đang kiểm thử signature, không filter SID khi muốn đếm toàn bộ.
- [ ] Kết quả query đã hoàn tất; không dùng limit để suy ra tổng count.
- [ ] Đối chiếu bằng flow ID, timestamp, signature ID và số lần xuất hiện.
- [ ] Không đưa credential, token hoặc dữ liệu nhạy cảm vào ảnh công khai.
- [ ] Lưu query và mốc thực nghiệm cùng ảnh.

### 11.3. Hạn chế và mở rộng

- Dữ liệu lab chỉ đến từ một Sensor, một tập thử HTTP và một ruleset tại thời điểm nhất định.
- Alert-only không cho phép dựng lại toàn bộ HTTP/flow/stats từ CloudWatch; phải giữ và bảo vệ log nguồn khi cần điều tra.
- Các phép đo latency chỉ ba mẫu mỗi lượt; cần tập mẫu lớn hơn, tải cao và đo theo thời gian.
- Count lịch sử khớp theo SID và tổng số; three-way E2E chỉ xác minh identity đầy đủ ở window cụ thể.
- Chưa xác minh dashboard, metric filter, CloudWatch Alarm, SNS, tự động phản ứng hoặc retention/lifecycle mới.
- Nên bổ sung truy vấn định kỳ, giám sát ingestion/scheduler lag và cơ chế cảnh báo khi mất log. Cần đánh giá chi phí query scan, phân quyền và dữ liệu nhạy cảm trước khi mở rộng.

## 12. Tổng hợp kết quả và kết luận

| Tiêu chí | Kết quả thực nghiệm |
| --- | --- |
| CloudWatch log group/stream | Đã xác minh |
| Log retention | 60 ngày tại lần kiểm tra |
| Positive trước reboot | 3/3 alert khớp |
| Negative trước reboot | Không có SID mục tiêu; HTTP event local chưa xác minh |
| Thống kê lịch sử | 74 alert / 4.632 event local |
| Giảm số lượng event gửi | 98,40% |
| Count theo SID | 5 nhóm khớp |
| Ingestion delay trước reboot | Trung bình 3.158,33 ms (n=3) |
| Ingestion delay sau reboot | Trung bình 3.132,33 ms (n=3) |
| E2E sau reboot | 4/4 test đạt yêu cầu SID mục tiêu |
| Count lịch sử sau reboot | 74, không đổi |
| E2E S3 cuối | 4/4 alert identity khớp ở Sensor, CloudWatch và S3 |
| Tính toàn vẹn JSONL local/S3 | Khớp từng byte |

CloudWatch Logs Insights cho phép khai thác các cảnh báo do Suricata tạo ra một cách tập trung. Việc lọc alert-only giúp hạn chế bản ghi chuyển tiếp không cần thiết trong phạm vi thử nghiệm, đồng thời giữ dữ liệu chi tiết ở local. Các truy vấn theo flow ID, signature ID, event_type và ingestion timestamp cung cấp cơ sở kiểm chứng chính xác hơn so với chỉ nhìn số lượng log trên console.

Kết quả trước/sau reboot và đối chiếu S3 cho thấy đường truyền alert trong môi trường lab hoạt động theo thiết kế, với những giới hạn đã nêu. Các số liệu cần được diễn giải theo cửa sổ và tập mẫu, không dùng làm cam kết sản xuất hoặc xác nhận mọi traffic đã được capture.

### Tài liệu và evidence liên quan

- [CloudWatch Integration](cloudwatch-integration.md) – cài đặt, ACL, cấu hình, E2E chi tiết.
- [Architecture](architecture.md) – kiến trúc tổng thể.
- [S3 Log Storage](s3-log-storage.md) – tự động hóa, lưu trữ và đối chiếu.
- [Troubleshooting](troubleshooting.md) – lỗi triển khai và truy vấn.
- [Evidence CloudWatch](../../evidence/week-03/cloudwatch-integration/screenshots/) – tập ảnh CloudWatch.
- [Evidence S3](../../evidence/week-03/s3-log-storage/screenshots/) – tập ảnh E2E S3.

Toàn bộ ảnh được tham chiếu bằng đường dẫn tương đối từ docs/week-03/cloudwatch-logs.md. Tài liệu lựa chọn các ảnh về truy vấn và kết quả phân tích; không sao chép lại toàn bộ ảnh cài đặt Agent. Hai nguồn số liệu chính là các tài liệu CloudWatch Integration và S3 Log Storage đã tổng hợp từ quá trình thực nghiệm của sinh viên.
