# Week 3 – Kiến trúc hệ thống Suricata IDS trên AWS

- **Môn học:** Cloud Computing đợt 2 – HK1 2026–2027.
- **Nhóm chủ đề:** Security & Compliance.
- **GVHD:** Huỳnh Xuân Phụng.
- **Sinh viên:** Nguyễn Trọng Thức – 24110349.
- **Môi trường:** AWS Learner Lab, Region `us-east-1`.
- **Phạm vi:** Kiến trúc tổng thể và trạng thái triển khai sau khi hoàn thành CloudWatch Integration, S3 Log Storage và các kiểm thử phục hồi.
- **Mốc đối chiếu kết quả:** 24/12/2026 (UTC).

> Tài liệu mô tả kiến trúc đã thực hiện trong lab, phân biệt với phương án ban đầu và đề xuất phát triển. Các mốc thời gian bên dưới sử dụng UTC. ID tài nguyên, địa chỉ, phiên bản và số liệu là các giá trị ghi nhận từ lần triển khai này, không phải thông số cố định cho mọi lần triển khai lại.

## Mục lục

- [1. Mục tiêu và phạm vi](#1-mục-tiêu-và-phạm-vi)
- [2. Kiến trúc tổng thể](#2-kiến-trúc-tổng-thể)
- [3. Kiến trúc mạng và tài nguyên AWS](#3-kiến-trúc-mạng-và-tài-nguyên-aws)
- [4. Thu thập lưu lượng bằng VPC Traffic Mirroring](#4-thu-thập-lưu-lượng-bằng-vpc-traffic-mirroring)
- [5. Kiến trúc Suricata Sensor](#5-kiến-trúc-suricata-sensor)
- [6. Luồng giám sát CloudWatch Logs](#6-luồng-giám-sát-cloudwatch-logs)
- [7. Luồng lưu trữ Amazon S3](#7-luồng-lưu-trữ-amazon-s3)
- [8. Bảo mật và phân quyền](#8-bảo-mật-và-phân-quyền)
- [9. Tính sẵn sàng và khả năng phục hồi](#9-tính-sẵn-sàng-và-khả-năng-phục-hồi)
- [10. Kiểm thử End-to-End](#10-kiểm-thử-end-to-end)
- [11. Quản lý mã nguồn và cấu hình](#11-quản-lý-mã-nguồn-và-cấu-hình)
- [12. Đánh giá và hướng phát triển](#12-đánh-giá-và-hướng-phát-triển)
- [13. Kết luận](#13-kết-luận)

## 1. Mục tiêu và phạm vi

Dự án xây dựng một hệ thống phát hiện xâm nhập mạng (Network Intrusion Detection System – NIDS) trên AWS bằng Suricata và VPC Traffic Mirroring. Thay vì cài IDS trực tiếp trên Web Server, lưu lượng mạng của Web Server được sao chép đến EC2 Sensor chuyên biệt để phân tích. Sensor sử dụng các bộ luật phát hiện, ghi log local và chuyển tiếp cảnh báo đến hai dịch vụ lưu trữ của AWS.

Các mục tiêu thiết kế:

- Tách hệ thống cung cấp dịch vụ web khỏi hệ thống giám sát an ninh.
- Quan sát HTTP request và response trong phạm vi kiểm thử nội bộ mà không đưa Sensor vào đường truyền chính.
- Kiểm tra và lựa chọn đường truyền mirrored traffic phù hợp dựa trên kết quả thực nghiệm packet reordering.
- Giữ log EVE JSON đầy đủ trên Sensor, chỉ chuyển các bản ghi cảnh báo cần thiết lên CloudWatch và S3.
- Sử dụng CloudWatch Logs để tra cứu, phân tích cảnh báo tập trung với độ trễ thấp.
- Tự động lưu trữ alert trên S3 dưới dạng JSONL nén GZIP, kiểm tra được tính toàn vẹn dữ liệu.
- Duy trì checkpoint, xử lý backlog và tự khởi động lại các dịch vụ sau reboot.
- Quản lý script, cấu hình và minh chứng bằng repository để có thể kiểm tra, bảo trì và tái triển khai.

Hệ thống là **IDS thụ động**, không phải IPS inline, không thực hiện chặn gói tin hoặc tự động cách ly EC2. Nội dung này là tài liệu tổng hợp kiến trúc; chi tiết từng bước và toàn bộ ảnh minh chứng được lưu trong các tài liệu chuyên đề.

## 2. Kiến trúc tổng thể

### 2.1. Sơ đồ triển khai hiện tại

```mermaid
flowchart TB
    subgraph AWS["AWS - us-east-1"]
        subgraph VPC["suricata-vpc - 10.20.0.0/16"]
            subgraph APP["App subnet - 10.20.1.0/24 - us-east-1a"]
                C["EC2 Client<br/>10.20.1.10"]
                W["EC2 Web Server / nginx<br/>10.20.1.20"]
                C <-->|HTTP TCP 80| W
            end
            subgraph MON["Monitor subnet - 10.20.2.0/24 - us-east-1a"]
                N["Sensor ENI<br/>10.20.2.20"]
                S["Suricata IDS - ens5<br/>AF_PACKET / ET Open"]
                H["Health service<br/>TCP 8081"]
                E["Local eve.json"]
                A["CloudWatch Agent<br/>Alert-only"]
                T["systemd timer<br/>5 phút"]
                SCH["S3 Scheduler<br/>Checkpoint và snapshot"]
                U["S3 Uploader<br/>GZIP / SHA-256"]
                N --> S
                S --> E
                H -. Kiểm tra trạng thái .-> S
                E --> A
                E --> SCH
                T --> SCH
                SCH --> U
            end
            W ==>|Traffic Mirroring<br/>Direct ENI - VXLAN UDP 4789| N
        end
        CW["Amazon CloudWatch Logs<br/>Log group / log stream"]
        Q["CloudWatch Logs Insights"]
        B["Amazon S3<br/>Versioning / SSE-S3"]
        I["IAM LabRole<br/>LabInstanceProfile"]
        SSM["AWS Systems Manager<br/>Session Manager"]
        A -->|HTTPS 443| CW
        CW --> Q
        U -->|HTTPS 443| B
        I -. Instance credentials .-> A
        I -. Instance credentials .-> U
        SSM -. Quản trị .-> S
    end
```

**Hình 1. Kiến trúc vận hành sau khi hoàn thành Week 3.** Direct ENI là đường mirror được sử dụng trong các lần kiểm thử cuối; NLB đã triển khai và đánh giá trước đó nhưng không nằm trong đường mirror hiện tại. Các mũi tên đến CloudWatch và S3 thể hiện hai pipeline độc lập sử dụng cùng nguồn log, không phải luồng S3 lấy dữ liệu từ CloudWatch.

### 2.2. Phân tách các luồng

| Luồng | Đường đi | Chức năng |
| --- | --- | --- |
| Application traffic | Client ↔ Web Server | HTTP request/response trên TCP 80 |
| Mirrored traffic | Web ENI → Sensor ENI | Bản sao lưu lượng được đóng gói VXLAN, UDP 4789 |
| Detection | Sensor ENI → Suricata → EVE JSON | Phân tích packet, áp dụng rule và ghi sự kiện |
| Monitoring | EVE JSON → CloudWatch Agent → CloudWatch Logs | Tra cứu và theo dõi alert tập trung |
| Evidence storage | EVE JSON → Scheduler → Uploader → S3 | Lưu alert theo cửa sổ thời gian, nén và xác minh |
| Management | Session Manager → EC2; systemd → dịch vụ | Quản trị, kiểm tra trạng thái và phục hồi |

Lưu lượng ứng dụng chỉ đi giữa Client và Web Server. Việc dừng Sensor có thể làm mất khả năng giám sát lưu lượng trong thời gian gián đoạn, nhưng Sensor không phải hop bắt buộc của kết nối HTTP. Đây là lợi ích của mô hình IDS thụ động; không đồng nghĩa với việc hệ thống đảm bảo thu được toàn bộ packet dưới mọi tải.

### 2.3. Các tầng chức năng

| Tầng | Thành phần | Đầu ra |
| --- | --- | --- |
| Mạng | VPC, subnet, ENI, Security Group, Traffic Mirroring | Bản sao gói tin chuyển tới Sensor |
| Phân tích | Suricata, AF_PACKET, ruleset | EVE JSON chứa alert và các event khác |
| Giám sát | CloudWatch Agent, CloudWatch Logs, Logs Insights | Alert có thể truy vấn |
| Lưu trữ | Python Scheduler, Uploader, S3 | Object `.jsonl.gz`, metadata, checksum, phiên bản |
| Vận hành | systemd, health service, checkpoint, journal | Trạng thái dịch vụ, tiến độ xử lý, log kỹ thuật |

## 3. Kiến trúc mạng và tài nguyên AWS

### 3.1. VPC, subnet và định tuyến

| Tài nguyên | Giá trị ghi nhận |
| --- | --- |
| AWS Region | `us-east-1` – N. Virginia |
| VPC | `suricata-vpc`, CIDR `10.20.0.0/16` |
| VPC ID | `vpc-015d40afe52f4cb24` |
| App subnet | `suricata-app-subnet`, `10.20.1.0/24` |
| App subnet ID | `subnet-0d82cb9a23bb23e24` |
| Monitor subnet | `suricata-monitor-subnet`, `10.20.2.0/24` |
| Monitor subnet ID | `subnet-0cdba1a5596220e6f` |
| Availability Zone | `us-east-1a` (cả hai subnet) |
| MapPublicIpOnLaunch | Tắt ở cả hai subnet tại lần rà soát |
| IAM role / instance profile | `LabRole` / `LabInstanceProfile` |

App subnet chứa Client và Web Server; monitor subnet chứa Sensor để phân tách vai trò giám sát và ứng dụng. Hai subnet cùng VPC sử dụng đường định tuyến local cho kết nối nội bộ. Hạ tầng ban đầu có Internet Gateway và default route; khả năng kết nối từ Sensor đến endpoint CloudWatch/S3 đã được kiểm tra bằng thực nghiệm. Không suy ra từ việc tắt tự động cấp public IP rằng các instance chắc chắn không có public IP hoặc không có đường Internet. Không có đủ minh chứng để xác nhận NAT Gateway hay VPC endpoint được triển khai trong phương án cuối.

![Rà soát VPC và subnet](../../evidence/week-03/infrastructure-review/screenshots/01-vpc-subnet-review.png)

*Hình 2. Rà soát VPC và subnet trước khi tiếp tục tích hợp.*

### 3.2. EC2 và địa chỉ mạng

| Thuộc tính | Client | Web Server | Sensor |
| --- | --- | --- | --- |
| Name | suricata-client | suricata-web | suricata-sensor |
| Instance ID | `i-0add01289fbf74e8d` | `i-05af0dde755548273` | `i-0818a0f51591b1f47` |
| Instance type | t3.micro | m5.large | t3.large |
| Hệ điều hành | Amazon Linux 2023 | Amazon Linux 2023 | Ubuntu 24.04.5 LTS |
| Private IP | 10.20.1.10 | 10.20.1.20 | 10.20.2.20 |
| ENI ID | `eni-012330b7bbe745841` | `eni-05e47aa0dd0617d33` | `eni-029dc665bb49ac33c` |
| Vai trò | Tạo traffic kiểm thử | nginx HTTP và nguồn mirror | IDS, chuyển tiếp và lưu trữ alert |

Web Server là nguồn mirror được chọn trong thí nghiệm. Client tạo request HTTP hợp lệ đến Web Server; Sensor thu nhận bản sao và không phục vụ request web thay cho Web Server.

![Rà soát ba EC2 instance](../../evidence/week-03/infrastructure-review/screenshots/02-ec2-instance-review.png)

*Hình 3. Các EC2 instance trong hệ thống.*

### 3.3. Kết nối cần thiết và Security Group

| Nguồn | Đích | Giao thức/cổng | Mục đích và yêu cầu |
| --- | --- | --- | --- |
| Client | Web Server | TCP 80 | Cho phép request HTTP nội bộ từ Client |
| Web ENI | Sensor ENI | UDP 4789 | Đường VXLAN của phương án Direct ENI; SG Sensor phải cho phép nguồn mirror phù hợp |
| Sensor local | Health service | TCP 8081 | Kiểm tra `/health` qua loopback |
| Sensor | CloudWatch Logs | TCP 443 | Truy cập endpoint AWS được cấu hình |
| Sensor | Amazon S3 | TCP 443 | Gửi object và đọc lại để xác minh nếu có quyền |
| EC2 được quản trị | SSM endpoint | TCP 443 | Kết nối Session Manager theo điều kiện hạ tầng và IAM |
| Web ENI → NLB → Sensor | UDP 4789 | Phương án ban đầu | Listener/target group NLB của thí nghiệm trước |
| NLB → Sensor | TCP 8081 | Phương án ban đầu | Health check HTTP `/health` |

SG thực hiện phân tách quyền truy cập mạng theo vai trò. Đặc biệt không dùng rule cũ chỉ cho phép NLB để mặc định rằng Direct ENI sẽ nhận được traffic; khi chuyển kiến trúc cần kiểm tra đường UDP 4789 thực tế. Bảng trên là ma trận kết nối chức năng, không phải bản dump đầy đủ các rule SG cuối cùng; không mở rộng inbound ra Internet chỉ để kiểm thử.

![Security group cho Direct ENI](../../evidence/week-03/packet-reordering/screenshots/08-sensor-direct-eni-security-group.png)

*Hình 4. Điều chỉnh Security Group để kiểm tra đường mirror Direct ENI.*

## 4. Thu thập lưu lượng bằng VPC Traffic Mirroring

### 4.1. Thành phần của Traffic Mirroring

| Thành phần | Vai trò |
| --- | --- |
| Mirror source | Web Server ENI; nguồn tạo bản sao packet |
| Mirror filter | Chọn lưu lượng HTTP TCP 80 trong kịch bản kiểm thử, gồm hai chiều phù hợp |
| Mirror target | ENI của Sensor trong phương án cuối; NLB nội bộ trong phương án ban đầu |
| Mirror session | Liên kết source – filter – target và các tham số session |
| VXLAN | Đóng gói frame/packet được sao chép trong luồng UDP 4789 |

Ở lần rà soát ban đầu, session `suricata-http-session` có ID `tms-0830e987fc12721c6`, filter `tmf-0572fc342cdceaa00` và target NLB ID `tmt-0ece8068afc837136`. Đây là thông tin lịch sử trước khi chuyển target; khi triển khai lại cần xác minh ID và cấu hình session đang hoạt động.

Trong luồng HTTP, Client gửi request đến Web Server và Web Server trả response. Mirror được thiết lập trên ENI Web Server để chọn lưu lượng liên quan, gửi bản sao qua đường VXLAN đến Sensor. Suricata tiếp nhận, xử lý dữ liệu mạng và kiểm tra signature. Filter TCP 80 không có nghĩa toàn bộ giao thức, cổng hoặc lưu lượng mã hóa của VPC đều được phân tích.

### 4.2. Phương án ban đầu: NLB nội bộ

```mermaid
flowchart LR
    C["Client"] <-->|HTTP 80| W["Web Server"]
    W -->|Mirror VXLAN 4789| N["Internal NLB"]
    N -->|UDP target group 4789| S["Sensor ENI"]
    N -.->|HTTP health 8081| H["Health service"]
    S --> D["Suricata"]
```

NLB `suricata-nlb` sử dụng UDP target group `suricata-udp-tg` kết nối Sensor; HTTP health check sử dụng cổng 8081. Kiến trúc ban đầu có thêm tầng trung gian giữa Web ENI và Sensor. NLB target healthy chỉ chứng minh endpoint health được thiết kế có phản hồi phù hợp tại thời điểm kiểm tra, không khẳng định mọi mirrored packet đến đúng thứ tự.

![Rà soát NLB target health](../../evidence/week-03/infrastructure-review/screenshots/03-nlb-target-health-review_1.png)

*Hình 5. Kiểm tra NLB và trạng thái target trong phương án ban đầu.*

### 4.3. Phương án cuối: Direct ENI

```mermaid
flowchart LR
    C["Client"] <-->|HTTP 80| W["Web Server ENI"]
    W ==>|Mirror VXLAN UDP 4789| ENI["Sensor ENI"]
    ENI --> S["Suricata - ens5"]
    S --> E["EVE JSON"]
```

Sau khi kiểm tra thứ tự TCP sequence tại Sensor, dự án thay mirror target sang ENI của Sensor. Phương án này loại bỏ NLB khỏi đường truyền mirrored traffic đang được kiểm thử. NLB là tài nguyên đã qua triển khai và đánh giá, không có căn cứ trong tài liệu này để kết luận nó đã bị xóa.

![Mirror target Direct ENI](../../evidence/week-03/packet-reordering/screenshots/09-direct-eni-mirror-target.png)

*Hình 6. Tạo/rà soát mirror target Direct ENI.*

![Mirror session sau chuyển đổi](../../evidence/week-03/packet-reordering/screenshots/11-mirror-session-after-switch.png)

*Hình 7. Session sử dụng target sau chuyển đổi.*

### 4.4. Kết quả so sánh và lý do lựa chọn

| Phương án | Flow có reordering / tổng flow | Tỷ lệ quan sát |
| --- | ---: | ---: |
| NLB – baseline | 7/10 | 70% |
| Direct ENI – baseline | 1/10 | 10% |
| Direct ENI – kiểm thử mở rộng | 0/30 | 0% |

![Thống kê TCP qua NLB](../../evidence/week-03/packet-reordering/screenshots/05b-nlb-tcp-order-summary.png)

*Hình 8. Kết quả baseline theo đường NLB.*

![Thống kê TCP qua ENI](../../evidence/week-03/packet-reordering/screenshots/16-eni-tcp-order-summary.png)

*Hình 9. Kết quả baseline sau thay đổi Direct ENI.*

![Tổng hợp kiểm thử mở rộng](../../evidence/week-03/packet-reordering/screenshots/27-eni-extended-alert-summary.png)

*Hình 10. Tổng hợp cảnh báo trong kiểm thử mở rộng Direct ENI.*

Kết quả quan sát hỗ trợ việc chọn Direct ENI trong môi trường lab: đường mirror đơn giản hơn, số flow gặp đảo thứ tự giảm trong hai tập baseline cùng cỡ mẫu. Tập mở rộng không ghi nhận reordering. Tuy nhiên, các thử nghiệm không đủ để khẳng định NLB luôn gây đảo thứ tự hoặc Direct ENI đảm bảo không xảy ra reordering; không phải mọi lỗi xử lý TCP đều được quy về NLB. Phương án Direct ENI còn gắn đích mirror với một ENI cụ thể nên không tự cung cấp khả năng cân bằng tải hoặc failover qua nhiều Sensor.

Chi tiết phân tích, phương pháp đối chiếu packet và các trường hợp bất thường: [Packet Reordering](packet-reordering.md).

## 5. Kiến trúc Suricata Sensor

### 5.1. Thành phần xử lý mạng và cảnh báo

| Thông số | Giá trị |
| --- | --- |
| Hệ điều hành | Ubuntu 24.04.5 LTS |
| Suricata | 8.0.9 |
| Capture interface | `ens5` |
| Capture mode quan sát được | `AF_PACKET_DEV` |
| Ruleset | ET Open và các luật Suricata đang được nạp |
| Số rule đã load | 53.766 |
| Rule failed / skipped | 0 / 0 trong lần kiểm tra |
| Log nguồn | `/var/log/suricata/eve.json` |
| Health check | `http://127.0.0.1:8081/health` |

```mermaid
flowchart TD
    P["Mirrored packet tại ens5"] --> D["Suricata capture / decode"]
    D --> F["Flow tracking và stream / protocol analysis"]
    F --> R["Signature detection"]
    D --> L["EVE JSON"]
    F --> L
    R --> L
    L --> X["Các event: alert, http, flow, stats..."]
    X --> CW["CloudWatch Agent - lọc alert"]
    X --> SS["S3 Scheduler - lọc alert theo cửa sổ"]
```

Sơ đồ thể hiện luồng xử lý logic, không mô tả chính xác mọi thread và thứ tự thực thi bên trong Suricata.

### 5.2. EVE JSON là nguồn dữ liệu chung

Mỗi dòng EVE JSON biểu diễn một event. Các trường được sử dụng khi đối chiếu gồm `timestamp`, `event_type`, `flow_id`, `src_ip`, `dest_ip` và thông tin `alert.signature_id`, `alert.signature` đối với alert. Các event HTTP chứa thông tin transaction nếu được ghi nhận.

```json
{
  "event_type": "alert",
  "timestamp": "2026-12-24T00:26:52.580269+0000",
  "flow_id": 1364709157172457,
  "src_ip": "10.20.1.20",
  "dest_ip": "10.20.1.10",
  "alert": {
    "signature_id": 2100498,
    "signature": "GPL ATTACK_RESPONSE id check returned root"
  }
}
```

Ví dụ trên chỉ trích các trường từ alert thực tế của lần E2E, không phải toàn bộ bản ghi nguồn. Cảnh báo signature không phải kết luận máy chủ đã bị xâm nhập; nội dung response là dữ liệu mô phỏng được chuẩn bị ở môi trường lab.

`flow_id` hỗ trợ liên kết các event thuộc cùng flow nhưng một flow có thể chứa nhiều alert. Vì vậy, khi đối chiếu đầy đủ phải dùng thêm timestamp và signature ID hoặc các trường nhận dạng cần thiết, không chỉ đếm số flow.

### 5.3. Dịch vụ trên Sensor

| Dịch vụ | Vai trò | Trạng thái hoạt động mong muốn |
| --- | --- | --- |
| `suricata.service` | Capture và detection | active, chạy liên tục |
| `suricata-health.service` | Health HTTP 8081 | active, chạy liên tục |
| `amazon-cloudwatch-agent.service` | Đọc và gửi alert | active, chạy liên tục |
| `suricata-s3-upload.timer` | Kích hoạt scheduler | enabled, active (waiting) |
| `suricata-s3-upload.service` | Xử lý từng batch S3 | oneshot; inactive sau lần chạy thành công |

Health trả HTTP 200 với JSON `{"status": "healthy", "suricata": "active"}` trong lần kiểm tra sau reboot. Health là tín hiệu trạng thái nhanh; không tự chứng minh Suricata bắt được mirrored packet hoặc CloudWatch/S3 hoạt động đầy đủ. Cần kết hợp thử nghiệm capture và E2E.

![Suricata tự khởi động lại](../../evidence/week-03/sensor-reboot-validation/screenshots/05-suricata-autostart-after-reboot.png)

*Hình 11. Kiểm tra Suricata tự khởi động sau reboot.*

![Health service sau reboot](../../evidence/week-03/sensor-reboot-validation/screenshots/08-health-service-after-reboot.png)

*Hình 12. Kiểm tra health service.*

## 6. Luồng giám sát CloudWatch Logs

### 6.1. Thiết kế pipeline

```mermaid
flowchart LR
    E["eve.json<br/>Toàn bộ event local"] --> A["CloudWatch Agent<br/>cwagent + ACL đọc"]
    A --> F{"event_type = alert?"}
    F -->|Có| G["CloudWatch Log Group"]
    F -->|Không| X["Không gửi; vẫn lưu local"]
    G --> S["Log Stream theo Sensor"]
    S --> Q["CloudWatch Logs Insights"]
```

| Thông số | Giá trị |
| --- | --- |
| CloudWatch Agent | 1.300075.0b2061 |
| Tài khoản runtime | `cwagent` |
| Log source | `/var/log/suricata/eve.json` |
| Log group | `/aws/lab/suricata-ids/alerts` |
| Log stream | `suricata-sensor-i-0818a0f51591b1f47` |
| Retention | 60 ngày tại thời điểm kiểm tra |
| Bộ lọc | `event_type = alert` |
| Force flush interval | 5 giây |
| Kết nối đến AWS | HTTPS TCP 443 |
| Xác thực | IAM instance profile |

ACL cấp cho `cwagent` quyền đọc file và truy cập thư mục chứa log cần thiết mà không cấp quyền ghi log. CloudWatch Agent làm việc độc lập với scheduler S3, vì vậy việc xử lý backlog S3 không phải điều kiện để CloudWatch nhận alert.

![Cấu hình ACL CloudWatch Agent](../../evidence/week-03/cloudwatch-integration/screenshots/09b-cloudwatch-agent-acl-configuration.png)

*Hình 13. ACL cho tài khoản CloudWatch Agent.*

![Cấu hình alert-only](../../evidence/week-03/cloudwatch-integration/screenshots/11-cloudwatch-agent-alert-configuration.png)

*Hình 14. Cấu hình nguồn log, bộ lọc và đích CloudWatch.*

![Log Stream CloudWatch](../../evidence/week-03/cloudwatch-integration/screenshots/17-cloudwatch-log-stream-console.png)

*Hình 15. Log Stream trên AWS Console.*

### 6.2. Hiệu quả lọc và độ trễ

Trong phạm vi lịch sử từ 17/12/2026 00:00 UTC đến 23/12/2026 15:20 UTC, có 4.632 event trong log local, trong đó 74 alert. CloudWatch nhận 74 alert thuộc phạm vi đối chiếu và không ghi nhận các loại event khác trong tập này.

- Số event không gửi: 4.632 − 74 = 4.558.
- Tỷ lệ giảm số lượng bản ghi gửi đi: 4.558 / 4.632 × 100 = **98,40%**.
- Độ trễ ingestion trung bình quan sát trước reboot: **3,158 giây** (3 mẫu).
- Độ trễ ingestion trung bình sau reboot: **3,132 giây** (3 mẫu).

Đây là tỷ lệ theo số lượng bản ghi, không phải tỷ lệ byte hay số tiền tiết kiệm. Độ trễ là chênh lệch giữa timestamp sự kiện và thời điểm CloudWatch tiếp nhận trong các mẫu thử, không bao gồm cam kết về độ trễ phát hiện hoặc thời gian kích hoạt CloudWatch Alarm.

![Kiểm tra alert-only](../../evidence/week-03/cloudwatch-integration/screenshots/31-cloudwatch-alert-only-filter-verification.png)

*Hình 16. Đối chiếu loại event giữa nguồn local và CloudWatch.*

Tài liệu chi tiết: [CloudWatch Integration](cloudwatch-integration.md).

## 7. Luồng lưu trữ Amazon S3

### 7.1. Thành phần và phân chia trách nhiệm

| Thành phần | Trách nhiệm |
| --- | --- |
| `scheduled-s3-upload.py` | Kiểm tra nguồn, lập kế hoạch cửa sổ, tạo snapshot, điều phối upload và cập nhật checkpoint |
| `upload-alerts-to-s3.py` | Xử lý alert, GZIP, SHA-256, upload có điều kiện, xác minh object |
| `suricata-s3-upload.service` | Chạy scheduler bằng systemd |
| `suricata-s3-upload.timer` | Kích hoạt service tự động theo lịch UTC |
| `checkpoint.json` | Lưu vị trí thời gian làm việc tiếp theo và thông tin nguồn |
| `pending/` | Lưu snapshot chờ xử lý hoặc cần retry |
| `upload.lock` | Ngăn các lần scheduler đồng thời trên cùng Sensor |

Cả hai script chạy bằng Python 3.12.3 trong virtual environment `/opt/suricata/s3-venv/`, sử dụng Boto3/Botocore 1.45.7 tại thời điểm kiểm tra. Việc dùng venv tách dependency khỏi Python mặc định của hệ điều hành.

### 7.2. Cửa sổ xử lý và checkpoint

| Tham số | Giá trị |
| --- | --- |
| Window | 300 giây (5 phút) |
| Grace | 120 giây (2 phút) |
| Max windows | 12 mỗi lượt scheduler |
| Chu kỳ timer | 5 phút, các mốc chia hết cho 5 phút theo UTC |
| Persistent | true |
| AccuracySec | 1 giây |
| RandomizedDelaySec | 0 |
| Checkpoint | `/var/lib/suricata-s3-upload/checkpoint.json` |
| Snapshot directory | `/var/lib/suricata-s3-upload/pending/` |

Mỗi cửa sổ theo dạng `[start, end)`. Scheduler lấy thời điểm hiện tại trừ grace 120 giây, làm tròn xuống ranh giới 5 phút để xác định eligible end. Chỉ cửa sổ đã đủ điều kiện mới được xử lý. Checkpoint `next_start` là thời điểm bắt đầu cửa sổ tiếp theo, không phải thời điểm ghi alert gần nhất.

Ví dụ: lượt chạy 00:35 UTC xử lý cửa sổ 00:25–00:30 UTC nếu checkpoint là 00:25 và eligible end là 00:30. Alert phát sinh 00:26:52 nằm trong cửa sổ này. Grace giúp hạn chế việc đọc cửa sổ quá sớm nhưng không bảo đảm xử lý mọi event đến trễ hơn khoảng cho phép. Do timer kích hoạt ở các mốc 5 phút, grace cấu hình 120 giây không đồng nghĩa với một lần upload luôn xảy ra sau đúng 120 giây.

### 7.3. Quy trình xử lý

```mermaid
flowchart TD
    T["Timer kích hoạt service"] --> L{"Lấy được file lock?"}
    L -->|Không| X["Không chạy đồng thời"]
    L -->|Có| C["Đọc checkpoint và kiểm tra nguồn"]
    C --> W{"Có cửa sổ đủ điều kiện?"}
    W -->|Không| END["Kết thúc"]
    W -->|Có| P["Tạo hoặc tái sử dụng snapshot"]
    P --> A{"Có alert?"}
    A -->|Không| K["Cập nhật checkpoint"]
    A -->|Có| G["GZIP xác định + SHA-256"]
    G --> U["Upload có điều kiện đến S3"]
    U --> V{"Upload / object được xác minh?"}
    V -->|Không| F["Giữ checkpoint và snapshot để retry"]
    V -->|Có| K
    K --> R["Xóa snapshot đã xử lý"]
    R --> M{"Còn cửa sổ trong giới hạn batch?"}
    M -->|Có| P
    M -->|Không| END
```

Nếu cửa sổ không có cảnh báo, hệ thống không tạo object rỗng nhưng checkpoint vẫn tiến đến cửa sổ tiếp theo. Nếu upload hoặc xác minh thất bại, cửa sổ không được đánh dấu hoàn thành. Snapshot hỗ trợ retry với dữ liệu ổn định; cập nhật checkpoint được thực hiện sau khi uploader báo thành công. File lock chỉ bảo vệ các tiến trình trên một Sensor, không phải cơ chế khóa phân tán.

Uploader nén GZIP theo cấu hình xác định, tính hash trước/sau nén, dùng compressed SHA-256 trong object key. Ghi có điều kiện tránh tạo object trùng khi key đã tồn tại; kiểm thử HTTP 412 và version của object trong prefix kiểm thử đã xác nhận cơ chế này. Không coi cơ chế đó là bảo đảm exactly-once cho mọi cửa sổ khi có thay đổi dữ liệu nguồn, log rotation hoặc sự cố ngoài phạm vi thử nghiệm.

![Kiểm thử conditional write](../../evidence/week-03/s3-log-storage/screenshots/64-sensor-s3-conditional-write-verification.png)

*Hình 17. Kiểm tra ghi có điều kiện nhằm tránh ghi trùng object.*

![Kích hoạt timer](../../evidence/week-03/s3-log-storage/screenshots/77-sensor-s3-systemd-timer-activation.png)

*Hình 18. Kích hoạt timer lưu trữ tự động.*

### 7.4. Bố trí lưu trữ trên S3

| Thuộc tính | Cấu hình đã xác minh |
| --- | --- |
| Bucket | `suricata-evidence-24110349` |
| Region | `us-east-1` |
| Production prefix của lab | `suricata/alerts/` |
| Format | JSON Lines, GZIP |
| Content-Type | `application/gzip` |
| Storage class | STANDARD |
| Versioning | Enabled |
| Encryption | SSE-S3, AES256 |
| Block Public Access | Bật cả bốn tùy chọn tại lần kiểm tra |
| Object integrity | SHA-256 dữ liệu gốc, dữ liệu nén và S3 checksum |

Cấu trúc key theo Sensor, ngày UTC và cửa sổ thời gian:

```text
suricata/alerts/
└── sensor=<instance-id>/
    └── year=YYYY/
        └── month=MM/
            └── day=DD/
                └── alerts-<start>-<end>-<compressed-sha256>.jsonl.gz
```

Ví dụ object được tạo tự động lúc 00:35 UTC ngày 24/12/2026:

```text
suricata/alerts/sensor=i-0818a0f51591b1f47/year=2026/month=12/day=24/
alerts-20261224T002500Z-20261224T003000Z-f103a0cd21c09e1f05d5757ff7f3f735338508085ca1ba85679060b81d83d7a1.jsonl.gz
```

Hai dòng trong ví dụ là một key duy nhất, ngắt dòng để dễ đọc. Metadata chứa số lượng alert, compressed SHA-256, original SHA-256, thời gian start/end, sensor ID, format và compression. Version ID và checksum do S3 trả về hỗ trợ việc xác minh đối tượng chính xác. Versioning không đồng nghĩa khóa bất biến: Object Lock chưa được xác minh do giới hạn IAM ở lab.

![Kiểm tra object tự động](../../evidence/week-03/s3-log-storage/screenshots/94-sensor-s3-e2e-automatic-object-verification.png)

*Hình 19. Kiểm tra object sau lượt upload tự động, metadata và các thuộc tính bảo mật.*

### 7.5. Vai trò khác nhau của hai đích lưu trữ

| Tiêu chí | CloudWatch Logs | Amazon S3 |
| --- | --- | --- |
| Mục đích | Giám sát và truy vấn cảnh báo | Lưu giữ dữ liệu để phục hồi, đối chiếu |
| Cách gửi | Agent hoạt động liên tục và gửi theo đợt | Scheduler xử lý cửa sổ đủ điều kiện |
| Dữ liệu | Bản ghi alert | File JSONL chứa alert, nén GZIP |
| Định danh | Log Group, Log Stream, event | Bucket, Object Key, Version ID |
| Kiểm tra | Đối chiếu event theo timestamp/flow/SID | Checksum, SHA-256, giải nén, so sánh byte |
| Retention | 60 ngày tại lần kiểm tra | Phụ thuộc cấu hình lưu giữ; chưa xác nhận lifecycle dài hạn |
| Độ trễ | Vài giây ở mẫu đã đo | Phụ thuộc timer, grace, backlog và thực thi |

Không thay thế CloudWatch bằng S3 hoặc ngược lại. Thiết kế sử dụng cùng log nguồn để bổ sung khả năng giám sát trực tiếp và lưu trữ có thể kiểm chứng.

Chi tiết các bước và 102 ảnh minh chứng: [S3 Log Storage](s3-log-storage.md).

## 8. Bảo mật và phân quyền

### 8.1. Các lớp kiểm soát

| Lớp | Cơ chế trong dự án | Phạm vi |
| --- | --- | --- |
| Mạng | VPC, subnet, SG, nguồn mirror xác định | Hạn chế đường kết nối và phân tách vai trò |
| Quyền AWS | EC2 instance profile dùng LabRole | Xác thực CloudWatch/S3 bằng IAM thay cho hard-code access key |
| Quản trị | SSM Session Manager | Quản trị instance thông qua kênh AWS |
| Quyền log | ACL cho cwagent | Quyền đọc cần thiết; không cấp quyền ghi eve.json |
| Trạng thái scheduler | Checkpoint root:root mode 600; runtime/pending mode 700 | Hạn chế truy cập dữ liệu trạng thái và snapshot |
| Dịch vụ | systemd, service hardening | Phân tách trách nhiệm và hạn chế đường ghi trong service |
| Truyền dữ liệu | HTTPS đến endpoint AWS | Bảo vệ kết nối API |
| S3 | Block Public Access, SSE-S3, Versioning | Hạn chế public access, mã hóa tại rest, quản lý phiên bản |
| Toàn vẹn | SHA-256, checksum, conditional write | Đối chiếu dữ liệu và hạn chế ghi trùng |

Trong Learner Lab, dùng `LabRole`/`LabInstanceProfile` do môi trường cung cấp. Không khẳng định role ấy đã đạt least privilege tuyệt đối: kiểm tra quyền thành công với API cần thiết không có nghĩa role không chứa quyền dư thừa. Nếu tách sang môi trường thực tế, nên thiết kế role riêng cho log writer và verifier, giới hạn phạm vi ARN, log group và S3 prefix cần dùng.

### 8.2. Bảo mật evidence và repository

- Không commit file credentials, private key, token, nội dung `.env` hoặc file PCAP thô.
- Khi công bố ảnh chụp console/terminal ra ngoài phạm vi môn học, rà soát thông tin tài khoản, email sinh viên, instance ID, đường dẫn và nội dung log nhạy cảm; che các giá trị cần thiết.
- Không chỉnh sửa nội dung log để làm thay đổi kết quả kiểm thử; lưu ảnh minh chứng theo mốc triển khai.
- CloudWatch và S3 hiện chỉ chuyển alert; EVE JSON local vẫn có thể chứa dữ liệu traffic và cần quản lý quyền/trữ lượng phù hợp.
- SHA-256 và object version giúp kiểm tra tính toàn vẹn, nhưng không thay thế quản trị IAM, audit và quy trình bảo quản bằng chứng chống sửa đổi.

## 9. Tính sẵn sàng và khả năng phục hồi

### 9.1. systemd và trạng thái sau reboot

Các dịch vụ Suricata, health và CloudWatch Agent cần tự khởi chạy; S3 timer phải được enable để kích hoạt service theo lịch. `Persistent=true` hỗ trợ timer khi có lịch bị bỏ qua trong lúc không hoạt động; checkpoint giúp scheduler nhận diện phạm vi thời gian cần tiếp tục xử lý. Không dựa vào riêng timer để giả định mọi cửa sổ bị bỏ lỡ đều đã được xử lý.

Trong kiểm thử trước khi reboot:

- Checkpoint `2026-12-24T00:05:00Z`.
- Backlog tại thời điểm 00:11:54 UTC: 0 cửa sổ.
- Các dịch vụ cần thiết hoạt động và S3 timer đã enable.

Sau reboot, boot ID thay đổi, uptime về gần 0; các dịch vụ active, timer enabled/active và health trả HTTP 200. Journal của boot mới:

| Lượt chạy | Checkpoint đầu | Cửa sổ xử lý | Checkpoint tiếp theo |
| --- | --- | --- | --- |
| 00:15:35–00:15:40 UTC | 00:05 | 00:05–00:10 | 00:10 |
| 00:20:00–00:20:02 UTC | 00:10 | 00:10–00:15 | 00:15 |

Snapshot đã xử lý được dọn và checkpoint không bị khởi tạo lại. Trạng thái inactive của oneshot service sau khi hoàn thành là hành vi phù hợp nếu journal và kết quả thành công, không phải lỗi chỉ vì service không còn active.

![Thực thi tự động sau reboot](../../evidence/week-03/s3-log-storage/screenshots/86-sensor-s3-post-reboot-automatic-execution.png)

*Hình 20. Journal boot mới cho thấy scheduler tiếp tục từ checkpoint trước reboot.*

### 9.2. Backlog và kiểm soát lỗi

| Trường hợp | Hành vi thiết kế | Cách kiểm chứng |
| --- | --- | --- |
| Không có alert | Không tạo object rỗng; vẫn tiến checkpoint | Journal SKIP, completed windows |
| Nhiều cửa sổ chờ | Xử lý tối đa 12 cửa sổ mỗi lượt | Summary và checkpoint tăng |
| Lỗi uploader | Giữ checkpoint/snapshot để retry | Kiểm thử failure recovery |
| Trùng key | Ghi có điều kiện, xác minh object phù hợp | Kiểm thử duplicate và conditional write |
| Scheduler đồng thời | File lock ngăn chạy chồng trên cùng host | Kiểm thử locking |
| Reboot | Tiếp tục từ checkpoint lưu trên disk | Boot ID, journal và checkpoint |
| Log nguồn thay đổi bất thường | Kiểm tra thông tin nguồn, tránh bỏ qua sai trạng thái | Preflight, journal, kiểm tra rotation |
| Mất Sensor hoặc mất volume | Không có failover tự động đã xác minh | Hạn chế kiến trúc |

Backlog ban đầu ở lần dry-run 23:20 là 82 cửa sổ; sau lần service thủ công và các lượt timer, số cửa sổ chờ giảm còn 52 tại 23:48 rồi về 0 tại 00:11:54. Kết quả chứng minh tiến độ xử lý trong kịch bản của lab, không bảo đảm tốc độ catch-up tương tự dưới mọi tải.

![Kiểm tra backlog recovery](../../evidence/week-03/s3-log-storage/screenshots/82-sensor-s3-timer-backlog-recovery-verification.png)

*Hình 21. Minh chứng theo dõi backlog của timer.*

### 9.3. Vận hành và quan sát trạng thái

Trên EC2 Sensor, các lệnh đọc trạng thái cơ bản:

```bash
systemctl is-active suricata.service suricata-health.service amazon-cloudwatch-agent.service
systemctl is-enabled suricata-s3-upload.timer
systemctl list-timers --all suricata-s3-upload.timer --no-pager
curl -i --max-time 5 http://127.0.0.1:8081/health
sudo journalctl -b -u suricata-s3-upload.service --no-pager -n 60
sudo cat /var/lib/suricata-s3-upload/checkpoint.json
sudo ls -lah /var/lib/suricata-s3-upload/pending/
```

Đây là các lệnh kiểm tra, không kích hoạt một lượt upload thủ công. Khi thử nghiệm automation, nên để timer tự chạy để chứng minh cơ chế kích hoạt chính xác. Không reset checkpoint hoặc xóa pending chỉ vì chưa đến lịch timer.

Chi tiết kiểm thử reboot: [Sensor Reboot Validation](sensor-reboot-validation.md), [CloudWatch Integration](cloudwatch-integration.md) và [S3 Log Storage](s3-log-storage.md).

## 10. Kiểm thử End-to-End

### 10.1. Kịch bản và thứ tự các bước

Lần kiểm thử cuối ngày 24/12/2026 UTC sử dụng ba request HTTP đến tài nguyên `positive.txt` tại Web Server nội bộ. Response mô phỏng chuỗi `uid=0(root)`, nhằm tạo alert SID 2100498. Đây là kịch bản dữ liệu kiểm thử được chuẩn bị trước, không phải khai thác một hệ thống bên ngoài.

```mermaid
sequenceDiagram
    participant C as Client
    participant W as Web Server
    participant S as Suricata Sensor
    participant E as eve.json
    participant CW as CloudWatch
    participant T as S3 Timer / Scheduler
    participant B as S3
    C->>W: 3 HTTP requests nội bộ
    W-->>C: HTTP 200 và response mô phỏng
    W-->>S: Mirrored packets qua Direct ENI
    S->>E: Ghi alert và event
    E-->>CW: Agent chuyển tiếp alert
    Note over T,B: 00:35 UTC xử lý cửa sổ 00:25-00:30
    T->>E: Đọc alert trong cửa sổ
    T->>B: GZIP, checksum, upload
    B-->>T: HTTP 200, version và checksum
    T->>T: Cập nhật checkpoint 00:30
    Note over E,B: Tải object, giải nén, đối chiếu Sensor, CloudWatch và S3
```

### 10.2. Kết quả thực nghiệm

| Nội dung | Kết quả |
| --- | --- |
| Thời gian request | 00:26:52, 00:26:54, 00:26:56 UTC |
| HTTP response ở Client | 3/3 HTTP 200 |
| Alert kiểm thử SID 2100498 | 3 |
| Alert bổ sung SID 2210044 | 1 (stream packet with invalid timestamp) |
| Tổng alert trong cửa sổ 00:25–00:30 | 4 |
| Timer kích hoạt | 00:35:00 UTC |
| Xác minh upload và checkpoint | 00:35:02 UTC |
| Object last modified | 00:35:03 UTC |
| Số alert ở Sensor / CloudWatch / S3 | 4 / 4 / 4 |
| Ba Flow ID kiểm thử | Có mặt tại cả ba nguồn |
| Toàn bộ danh tính alert trong cửa sổ | Khớp |
| Local JSONL và dữ liệu S3 sau giải nén | Khớp từng byte |
| Checkpoint kế tiếp | 00:30 UTC |
| Kết quả tổng thể | PASS trong phạm vi cửa sổ kiểm thử |

Một alert bổ sung xuất hiện trên cùng flow với alert kiểm thử đầu tiên, nên tổng bốn alert không mâu thuẫn với ba request. SID 2210044 được tính và đối chiếu như một cảnh báo riêng; không tự suy ra nguyên nhân chỉ từ chữ ký. Trong lần truy vấn HTTP event tức thời, không đủ bằng chứng cho cả ba HTTP event; tuy nhiên ba alert mục tiêu được ghi nhận và đối chiếu đầy đủ. Kết luận PASS áp dụng cho pipeline alert, không chứng minh capture đầy đủ mọi event HTTP hay packet.

![Journal upload tự động](../../evidence/week-03/s3-log-storage/screenshots/92-sensor-s3-e2e-automatic-upload-journal.png)

*Hình 22. Journal lượt 00:35 UTC cho thấy upload, kiểm tra object và cập nhật checkpoint.*

### 10.3. Kết quả nén và xác minh

| Chỉ tiêu | Giá trị |
| --- | ---: |
| JSONL gốc | 3.617 bytes |
| GZIP | 717 bytes |
| Dung lượng giảm | 2.900 bytes |
| Tỷ lệ giảm | 80,18% |
| Tỷ số nén | 5,04:1 |
| Kiểm tra object metadata | 8/8 PASS |
| Kiểm tra integrity | 12/12 PASS |

Các kiểm tra gồm hash gốc, hash nén, tính toàn vẹn GZIP, checksum S3, số alert, thống kê SID và dữ liệu sau giải nén khớp với nguồn local. Việc CloudWatch khớp danh tính alert không có nghĩa nội dung byte của toàn bộ CloudWatch event giống hệt tệp S3.

![Tải xuống và xác minh tính toàn vẹn](../../evidence/week-03/s3-log-storage/screenshots/95-sensor-s3-e2e-data-integrity-verification.png)

*Hình 23. Kết quả kiểm tra toàn vẹn sau khi tải object từ S3.*

![Đối chiếu ba nguồn](../../evidence/week-03/s3-log-storage/screenshots/96-sensor-s3-e2e-three-way-verification.png)

*Hình 24. Đối chiếu Sensor – CloudWatch – S3, kết luận PASS cho lần kiểm thử.*

## 11. Quản lý mã nguồn và cấu hình

### 11.1. Cấu trúc các file trọng tâm

```text
suricata-ids/
├── README.md
├── docs/
│   └── week-03/
│       ├── architecture.md
│       ├── packet-reordering.md
│       ├── sensor-reboot-validation.md
│       ├── cloudwatch-integration.md
│       └── s3-log-storage.md
├── sensor/
│   ├── health.py
│   ├── suricata-health.service
│   ├── runtime-directory.conf
│   ├── cloudwatch-agent-config.json
│   └── systemd/
│       ├── suricata-s3-upload.service
│       └── suricata-s3-upload.timer
├── scripts/
│   ├── cloudwatch-logs-insights-queries.txt
│   ├── upload-alerts-to-s3.py
│   └── scheduled-s3-upload.py
├── tests/
│   └── cloudwatch-e2e-test.sh
├── iac/
└── evidence/
    └── week-03/
        ├── infrastructure-review/
        ├── packet-reordering/
        ├── sensor-reboot-validation/
        ├── cloudwatch-integration/
        └── s3-log-storage/
```

Đây là cây file trọng tâm, không phải danh sách đầy đủ repository. Thư mục `iac/` phản ánh phần tổ chức mã nguồn dành cho Infrastructure as Code; chưa có căn cứ trong tài liệu này để khẳng định toàn bộ kiến trúc đã được provision bằng IaC.

### 11.2. Ánh xạ file repository và runtime

| Repository | Đích triển khai / chức năng |
| --- | --- |
| [sensor/cloudwatch-agent-config.json](../../sensor/cloudwatch-agent-config.json) | Cấu hình agent triển khai ở `/opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json` |
| [scripts/upload-alerts-to-s3.py](../../scripts/upload-alerts-to-s3.py) | `/opt/suricata/scripts/upload-alerts-to-s3.py` |
| [scripts/scheduled-s3-upload.py](../../scripts/scheduled-s3-upload.py) | `/opt/suricata/scripts/scheduled-s3-upload.py` |
| [sensor/systemd/suricata-s3-upload.service](../../sensor/systemd/suricata-s3-upload.service) | `/etc/systemd/system/suricata-s3-upload.service` |
| [sensor/systemd/suricata-s3-upload.timer](../../sensor/systemd/suricata-s3-upload.timer) | `/etc/systemd/system/suricata-s3-upload.timer` |
| [scripts/cloudwatch-logs-insights-queries.txt](../../scripts/cloudwatch-logs-insights-queries.txt) | Truy vấn phân tích alert dùng để kiểm chứng |
| [tests/cloudwatch-e2e-test.sh](../../tests/cloudwatch-e2e-test.sh) | Tạo HTTP traffic kiểm thử trên Client |

Checkpoint, pending snapshot, khóa tiến trình và log EVE JSON là dữ liệu vận hành trên Sensor; không sao chép vào Git như file cấu hình tĩnh.

### 11.3. SHA-256 các file triển khai lưu tại Windows

| File | SHA-256 (hex) tại lần đối chiếu cuối |
| --- | --- |
| upload-alerts-to-s3.py | `89d8b5929f4353d463d0b687063c7a6807b12a49bc0435d80518c8821a55f98c` |
| scheduled-s3-upload.py | `397e2bc44a2b03fdaf9e69386c1afe56e0ac54e7b6b0e5c106dcb225f62b8a93` |
| suricata-s3-upload.service | `638bbdcffa49aa3eff809379cd43d5d2a75e678d81d7012fa4ec9dfe893e6336` |
| suricata-s3-upload.timer | `5fedabcbba5e755121f9814bc125699da83ea3ab1e787bc048ded36f9d17f468` |

Hash được ghi lại từ lệnh PowerShell `Get-FileHash` do người thực hiện cung cấp. Khi chỉnh mã nguồn hoặc line ending thì hash có thể thay đổi; cần đối chiếu lại với file thực tế trên Sensor thay vì áp dụng cứng giá trị cũ.

## 12. Đánh giá và hướng phát triển

### 12.1. Đánh giá phương án

| Tiêu chí | Kết quả trong lab | Hạn chế còn lại |
| --- | --- | --- |
| Tách luồng ứng dụng và IDS | Mirror trực tiếp tới Sensor | Một Sensor, đích ENI cố định |
| Giảm packet reordering | Direct ENI cho kết quả tốt hơn ở các tập thử | Chưa kiểm thử đủ tải/giao thức |
| Phát hiện cảnh báo | Suricata + rule SID mục tiêu ghi nhận chính xác trong test | Không đo false positive/false negative toàn diện |
| Giám sát tập trung | CloudWatch nhận alert, Logs Insights truy vấn được | Không đánh giá alerting tự động hay SLA |
| Lưu trữ | S3 scheduler và uploader hoạt động, SHA-256 hợp lệ | Chưa xác minh lifecycle dài hạn, Object Lock |
| Phục hồi | Reboot, backlog, lock, retry đã kiểm tra | Chưa kiểm thử hỏng ổ đĩa hoặc mất cả AZ |
| Quản trị cấu hình | Script, systemd unit và hash | Chưa chứng minh IaC triển khai hoàn chỉnh |
| Bảo mật | IAM profile, ACL, HTTPS, SSE-S3, Block Public Access | LabRole chưa được chứng minh least privilege |

### 12.2. Những giới hạn cần nêu khi báo cáo

1. **Tính sẵn sàng:** cả hai subnet cùng AZ và chỉ có một Sensor. Không phải thiết kế HA nhiều AZ; khi sensor ngừng capture, packet phát sinh trong thời gian mất giám sát có thể không được phục hồi chỉ bằng checkpoint.
2. **Tính đầy đủ:** Traffic Mirroring và tập rule hiện tại giới hạn phạm vi quan sát; không có bảo đảm phát hiện mọi loại tấn công. HTTP kiểm thử không đại diện cho khả năng phân tích payload HTTPS.
3. **Tính toàn vẹn:** kiểm tra hash áp dụng dữ liệu đã trích và lưu trữ. Không chứng minh toàn bộ gói tin trên dây đều được ghi hoặc log chưa từng bị thay đổi trước khi trích xuất.
4. **Xử lý log dài hạn:** quét file EVE JSON ngày càng lớn có thể tăng CPU/I/O. Quy trình rotation/truncation, bản ghi đến trễ và retry khi nguồn biến động cần kiểm thử mở rộng, tránh tự động reset hoặc bỏ cửa sổ.
5. **Chống ghi trùng:** object key xác định và conditional write giúp tránh ghi trùng key; không phải bảo đảm exactly-once phân tán cho mọi kịch bản.
6. **Chi phí:** lọc event và nén giúp giảm dữ liệu trong mẫu thử; chi phí thực tế còn phụ thuộc ingestion, storage, request, truy vấn, retention và tài nguyên EC2 đang hoạt động. Chưa lập benchmark chi phí hoàn chỉnh cho kiến trúc cuối.

### 12.3. Đề xuất phát triển (chưa triển khai hoặc chưa xác minh trong tài liệu này)

- Mở rộng kiểm thử lưu lượng đa giao thức, tải cao, packet loss, reordering và mức sử dụng CPU/RAM/disk của Sensor.
- Đánh giá thiết kế nhiều Sensor hoặc các lựa chọn chuyển tiếp mirror khả dụng, kèm thử nghiệm failover và tính nhất quán khi thay target.
- Thiết kế log rotation tích hợp an toàn với scheduler; theo dõi checkpoint lag, snapshot tồn đọng và dung lượng log.
- Bổ sung giám sát lỗi upload, cảnh báo sức khỏe dịch vụ/Agent và các chỉ số backlog. Không đánh đồng việc CloudWatch nhận alert với việc đã tạo CloudWatch Alarm.
- Đánh giá S3 Lifecycle, chi phí lưu trữ, cơ chế audit, Object Lock và role riêng tối thiểu quyền tùy yêu cầu bảo quản log.
- Chuẩn hóa cấu hình thành IaC, tham số hóa VPC, subnet, ENI, tên log group và bucket; kiểm tra plan/template và thực nghiệm triển khai trước khi tuyên bố có thể tái tạo toàn bộ hệ thống.

### 12.4. Danh sách tài liệu chuyên đề và evidence

| Tài liệu / minh chứng | Nội dung |
| --- | --- |
| [README.md](../../README.md) | Tổng quan repository; cập nhật riêng nếu còn mô tả S3 là kế hoạch |
| [Packet Reordering](packet-reordering.md) | So sánh NLB và Direct ENI, phân tích packet |
| [Sensor Reboot Validation](sensor-reboot-validation.md) | Tự khởi động và kiểm tra mạng sau reboot |
| [CloudWatch Integration](cloudwatch-integration.md) | Agent, ACL, lọc, Logs Insights và E2E |
| [S3 Log Storage](s3-log-storage.md) | Bucket, uploader, scheduler, timer, checkpoint, 102 ảnh |
| [Evidence Week 3](../../evidence/week-03/) | Toàn bộ ảnh chụp và log đã lưu theo từng hạng mục |

Các hình trong tài liệu này được chọn từ các thư mục evidence tương ứng để minh họa kiến trúc và kết quả quan trọng. Không sao chép toàn bộ ảnh của tài liệu triển khai chuyên đề về đây. Đường dẫn ảnh tương đối được tính từ `docs/week-03/architecture.md`; cần giữ nguyên tên file và vị trí thư mục trong repository.

## 13. Kết luận

Sau Week 3, hệ thống đã hoàn thành luồng phát hiện và lưu trữ cảnh báo trong phạm vi AWS Learner Lab. Web Server cung cấp lưu lượng HTTP kiểm thử, VPC Traffic Mirroring đưa bản sao tới Direct ENI của Sensor; Suricata phân tích và ghi EVE JSON. CloudWatch Agent chuyển tiếp alert phục vụ giám sát tập trung, trong khi scheduler và uploader lưu cảnh báo theo cửa sổ UTC lên Amazon S3, kiểm tra GZIP, SHA-256, checksum và metadata.

Việc chuyển đường mirror từ NLB sang Direct ENI dựa trên kết quả đo packet reordering. Các bài kiểm thử cho thấy dịch vụ tự khởi động sau reboot, checkpoint tiếp tục được xử lý, backlog về 0 và object S3 được tạo tự động. Lần End-to-End cuối xác nhận ba alert kiểm thử và một alert bổ sung có mặt tại Sensor, CloudWatch và S3, dữ liệu local khớp dữ liệu S3 sau giải nén.

Kiến trúc đáp ứng mục tiêu học tập về VPC Traffic Mirroring, IDS, quản lý log tập trung, tự động hóa, phân quyền và kiểm tra toàn vẹn dữ liệu. Các giới hạn về một Sensor, một AZ, khả năng capture và phạm vi kiểm thử vẫn cần được ghi nhận khi đánh giá hoặc mở rộng dự án.
