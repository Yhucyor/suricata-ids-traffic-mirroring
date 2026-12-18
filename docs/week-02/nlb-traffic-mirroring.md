# Network Load Balancer và VPC Traffic Mirroring

> Tài liệu kỹ thuật Tuần 2. Mục tiêu là hiểu cách bản sao HTTP từ ENI của Web Server đến được Suricata Sensor.

## 1. Các thành phần của Traffic Mirroring

| Thành phần | Vai trò | Tên trong lab |
|---|---|---|
| Mirror Source | ENI nguồn cần sao chép lưu lượng. | eni-05e47aa0dd0617d33 của suricata-web |
| Mirror Filter | Chọn các gói nào được sao chép, theo hai chiều. | suricata-http-filter |
| Mirror Target | Đích nhận bản sao. | suricata-mirror-target (NLB) |
| Mirror Session | Liên kết source, filter, target với thứ tự, VNI và packet length. | suricata-http-session |
| VXLAN (Virtual eXtensible LAN) | Đóng gói dữ liệu mạng bên trong UDP. | UDP 4789 |
| VNI (VXLAN Network Identifier) | Mã mạng VXLAN của bản sao. | 6617414 |

```mermaid
flowchart LR
    C["Client 10.20.1.10"] <-->|"HTTP TCP 80"| W["Web Server"]
    W --- E["Web ENI"]
    E -->|"Sao chép"| F["Mirror Filter<br/>HTTP hai chiều"]
    F --> SES["Mirror Session<br/>Priority 1 / VNI 6617414"]
    SES --> T["Mirror Target<br/>Internal NLB"]
    T -->|"UDP 4789"| S["Suricata Sensor"]
```

Lưu lượng gốc vẫn đi giữa Client và Web. Các rule mirror chọn bản sao, không phải rule để cho phép hay chặn packet gốc của Security Group.

## 2. Cấu hình Mirror Filter

| Chiều nhìn từ ENI Web | Rule | Action | Protocol | Source CIDR | Source port | Destination CIDR | Destination port |
|---|---:|---|---|---|---|---|---|
| Ingress | 100 | accept | TCP (6) | 10.20.1.10/32 | Any | 10.20.1.20/32 | 80 |
| Egress | 100 | accept | TCP (6) | 10.20.1.20/32 | 80 | 10.20.1.10/32 | Any |

Ví dụ request thực tế dùng cổng Client 50836:

```mermaid
sequenceDiagram
    participant C as Client 10.20.1.10:50836
    participant W as Web ENI 10.20.1.20:80
    participant M as Mirror
    C->>W: TCP đến port 80 - ingress
    W-->>M: Bản sao request
    W->>C: TCP từ port 80 - egress
    W-->>M: Bản sao response
```

Vì chiều egress là lưu lượng rời Web, cổng 80 là **cổng nguồn**, không phải cổng đích. Nếu chọn destination port 80 cho egress, response thông thường về cổng tạm thời của Client sẽ không khớp rule.

AWS đánh giá rule theo thứ tự số tăng dần và dùng rule khớp đầu tiên. Số 100 ở hai bảng inbound và outbound là hai rule theo hai chiều khác nhau.

## 3. NLB và Health Check

| Thành phần | Giải thích | Cấu hình thực tế |
|---|---|---|
| Scheme | Phạm vi truy cập load balancer. | Internal |
| IP type | Loại địa chỉ. | IPv4 |
| Listener | Cổng/giao thức nhận dữ liệu. | UDP 4789 |
| Target Group | Nhóm đích nhận dữ liệu. | suricata-udp-tg – UDP 4789 |
| Registered target | Instance được đăng ký. | suricata-sensor |
| Health Check | Cơ chế kiểm tra đích còn khả dụng. | HTTP TCP 8081, /health, success 200 |
| Threshold | Số lần kiểm tra liên tiếp theo cấu hình. | Healthy 3, Unhealthy 3 |
| Interval / Timeout | Khoảng thời gian đánh giá, thời gian chờ. | 30 s / 6 s |
| Subnet | AZ đặt NLB. | suricata-monitor-subnet, us-east-1a |

NLB được chọn vì có listener UDP tương thích mirror target. ALB định tuyến ứng dụng HTTP/HTTPS và không phải đích UDP VXLAN phù hợp cho thiết kế này.

```mermaid
flowchart LR
    E["Traffic Mirror"] -->|"UDP 4789"| N["Internal NLB"]
    N -->|"UDP 4789"| S["Sensor AF_PACKET"]
    N -->|"HTTP GET /health - TCP 8081"| H["Python health service"]
    H -->|"Kiểm tra is-active"| D["suricata.service"]
    D -.->|"active / inactive"| H
    H -->|"HTTP 200 hoặc 503"| N
```

NLB health check dùng TCP/HTTP thay vì UDP vì target group UDP hỗ trợ kiểm tra sức khỏe bằng giao thức khác. Service Python trong lab trả 200 khi systemctl is-active thành công và 503 khi không thành công. Đây là kiểm tra trạng thái process, chưa bảo đảm decoder, ruleset, socket quản trị và khả năng sinh alert đều tốt.

### Security Group theo đường truyền thực tế

| Security Group | Chiều | Protocol / port | Nguồn hoặc đích đã cấu hình |
|---|---|---|---|
| ClientSG | Outbound | TCP 80 | Web IP 10.20.1.20/32 |
| WebSG | Inbound | TCP 80 | ClientSG |
| NlbSG | Inbound | UDP 4789 | Web IP 10.20.1.20/32 |
| NlbSG | Outbound | UDP 4789, TCP 8081 | Sensor IP 10.20.2.20/32 |
| SensorSG | Inbound | UDP 4789, TCP 8081 | NlbSG |

HTTPS outbound TCP 443 được dùng để tải phần mềm/quản trị. Bảng trên tập trung vào luồng dữ liệu và health check. AWS có quy tắc riêng cho source mirror: lưu lượng mirror outbound không chịu outbound Security Group của source theo cách lưu lượng ứng dụng thông thường chịu.

## 4. Cấu trúc VXLAN

```mermaid
flowchart TD
    A["Inner Ethernet + IP + TCP + HTTP"] --> B["Thêm VXLAN header<br/>VNI 6617414"]
    B --> C["Thêm UDP ngoài<br/>Destination 4789"]
    C --> D["Thêm IP và Ethernet ngoài"]
    D --> E["Chuyển qua NLB đến Sensor"]
    E --> F["Suricata giải mã VXLAN<br/>Phân tích inner packet"]
```

Cấu trúc khái quát tại Sensor:

    [Outer Ethernet][Outer IP][UDP][VXLAN][Inner Ethernet][Inner IP][TCP][HTTP]

Gói thực tế bắt được ngày 17/12/2026:

| Lớp | Địa chỉ |
|---|---|
| Outer UDP/IP | 10.20.1.20:65412 -> 10.20.2.20:4789 |
| VXLAN | VNI 6617414 |
| Inner request TCP/IP | 10.20.1.10:50836 -> 10.20.1.20:80 |
| Inner response TCP/IP | 10.20.1.20:80 -> 10.20.1.10:50836 |

Outer IP mô tả đường chuyển gói sao chép tại điểm bắt. Inner IP mô tả kết nối gốc cần phân tích. VNI là mã của lớp VXLAN, không phải cổng TCP/UDP hay mã VPC.

## 5. Kiểm tra session đã tạo

| Thông số | Giá trị |
|---|---|
| Session ID | tms-0830e987fc12721c6 |
| Target ID | tmt-0ece8068afc837136 |
| Filter ID | tmf-0572fc342cdceaa00 |
| Session number | 1 |
| VNI | 6617414 |
| PacketLength | 8500 byte |

PacketLength là cấu hình kích thước tối đa của bản sao, không phải mọi packet đều dài 8500 byte; giới hạn MTU của đường truyền vẫn cần được xem xét.

## 6. Hạn chế và lựa chọn

AWS ghi nhận gói mirror qua NLB/GWLB endpoint có thể đến sai thứ tự. Với thiết bị phân tích không xử lý được trường hợp này, AWS gợi ý xem xét ENI trực tiếp. Đồ án hiện giữ NLB và một Sensor trong một AZ để phù hợp lab, chưa chứng minh tính sẵn sàng cao.

| NLB làm mirror target | ENI trực tiếp |
|---|---|
| Hỗ trợ phân phối bản sao đến các target đã đăng ký. | Bản sao gửi trực tiếp đến một ENI. |
| Có health check và khả năng mở rộng thiết kế. | Kiến trúc đơn giản hơn cho một Sensor. |
| Có thể xảy ra out-of-order; phát sinh dịch vụ và chi phí NLB. | Không có chức năng cân bằng tải tích hợp của NLB. |

Chưa thực hiện đối chứng ENI trực tiếp ở Tuần 2; không thể kết luận định lượng phương án nào chính xác hoặc nhanh hơn. Xem [troubleshooting.md](troubleshooting.md) để biết sự cố TCP đã quan sát.
