# Kiến trúc triển khai thực tế – Tuần 2

Tuần 1 xây dựng thiết kế và hạ tầng nền tảng. Tuần 2 hiện thực hóa đường truyền HTTP, Traffic Mirroring và hệ thống IDS bằng các tài nguyên thực tế trong AWS Learner Lab.

## 1. Kiến trúc tổng thể

```mermaid
flowchart TB
    subgraph AWS["AWS us-east-1"]
        subgraph VPC["suricata-vpc — 10.20.0.0/16 — us-east-1a"]
            subgraph APP["Application subnet — 10.20.1.0/24"]
                C["Client EC2<br/>10.20.1.10"]
                W["Web EC2 / Nginx<br/>10.20.1.20:80"]
                E["Web ENI<br/>Nguồn Traffic Mirroring"]
                C <-->|"HTTP TCP 80"| W
                W --- E
            end
            subgraph MON["Monitoring subnet — 10.20.2.0/24"]
                N["Internal NLB<br/>UDP 4789"]
                T["Target group<br/>UDP 4789"]
                S["Sensor EC2<br/>10.20.2.20 / ens5"]
                H["Health endpoint<br/>TCP 8081 /health"]
                D["Suricata IDS<br/>AF_PACKET / VXLAN / ET Open"]
                L["Local logs<br/>eve.json / fast.log"]
                N --> T --> S --> D --> L
                N -->|"HTTP health check"| H
                H -->|"Kiểm tra trạng thái service"| D
            end
            E -->|"Bản sao VXLAN UDP 4789"| N
        end
        CW["CloudWatch Logs"]
        B["Amazon S3"]
        L -.->|"Tuần 3: tích hợp"| CW
        L -.->|"Tuần 3: tích hợp"| B
    end
    classDef future fill:#f5f5f5,stroke:#888,stroke-dasharray:5 5,color:#333
    class CW,B future
```

- Nét liền: thành phần và đường truyền đã triển khai/kiểm tra trong Tuần 2.
- Nét đứt: hướng tích hợp cảnh báo Tuần 3; chưa xác nhận dữ liệu IDS lên CloudWatch Logs/S3.
- Đường HTTP gốc không đi qua NLB hay Sensor. Sensor chỉ nhận bản sao.
- Kiến trúc lab sử dụng một AZ, một NLB và một Sensor; chưa có dự phòng Sensor hay kiểm chứng khả năng chịu lỗi.

## 2. Luồng gói mạng

```mermaid
sequenceDiagram
    participant C as Client EC2
    participant W as Web EC2 / ENI
    participant N as NLB
    participant S as Suricata Sensor
    C->>W: HTTP GET TCP 80
    W-->>N: Mirror request bằng VXLAN UDP 4789
    N-->>S: Chuyển bản sao request
    W->>C: HTTP response 200
    W-->>N: Mirror response bằng VXLAN UDP 4789
    N-->>S: Chuyển bản sao response
    S->>S: Giải mã VXLAN, TCP, HTTP
    S->>S: Đối chiếu ruleset và ghi log
```

Sơ đồ mô tả luồng logic: bản sao của gói ingress và egress ở Web ENI đi đến NLB, không phải ứng dụng Nginx chủ động gửi thêm một HTTP request. Thứ tự đến trên Sensor có thể khác thứ tự vẽ.

## 3. Mô hình đóng gói

```mermaid
flowchart TB
    A["Outer IP<br/>10.20.1.20 → 10.20.2.20"]
    B["Outer UDP<br/>Destination port 4789"]
    C["VXLAN<br/>VNI 6617414"]
    D["Inner Ethernet"]
    E["Inner IP<br/>10.20.1.10 → 10.20.1.20"]
    F["Inner TCP<br/>Client port → 80"]
    G["HTTP GET /?lab-test=1"]
    A --> B --> C --> D --> E --> F --> G
```

Giá trị outer IP và VNI lấy từ một gói quan sát trên Sensor sau khi NLB chuyển bản sao. Khi giải mã VXLAN, Suricata có thể phân tích IP, TCP và HTTP bên trong thay vì chỉ nhìn lớp UDP bên ngoài.

## 4. Bảng kết nối và nguyên tắc bảo mật

| Nguồn | Đích | Giao thức | Cổng đích | Vai trò |
|---|---|---|---|---|
| Client | Web | TCP | 80 | HTTP gốc |
| Web ENI (mirror) | Internal NLB | UDP | 4789 | Bản sao VXLAN |
| NLB | Sensor | UDP | 4789 | Chuyển bản sao |
| NLB | Sensor | TCP | 8081 | HTTP health check |
| Sensor | Kho phần mềm/rules | TCP/TLS | 443 | Cập nhật phần mềm và ruleset |
| Sensor hoặc thành phần thu thập log | CloudWatch Logs / S3 | HTTPS | 443 | Dự kiến Tuần 3 |

Các Security Group liên quan:

- ClientSG: cho kết nối HTTP đến Web, chỉ mở các luồng cần dùng.
- WebSG: cho ClientSG truy cập TCP 80.
- NlbSG: inbound UDP 4789 từ 10.20.1.20/32; outbound UDP 4789 và TCP 8081 đến 10.20.2.20/32.
- SensorSG: inbound UDP 4789 và TCP 8081 từ NlbSG; outbound HTTPS 443.

Không cần mở cổng UDP 4789 hoặc TCP 8081 cho toàn Internet. Việc sao chép và kiểm tra diễn ra trong môi trường lab. AWS có đặc thù riêng về rule Security Group phía nguồn đối với lưu lượng mirror; không đồng nhất filter mirror với Security Group.

## 5. Cấu hình chính

| Thành phần | Giá trị |
|---|---|
| NLB | suricata-nlb, Internal, IPv4 |
| Target group | suricata-udp-tg, Instance, UDP 4789 |
| Health check | HTTP /health, port 8081, status 200 |
| Mirror source | Web ENI eni-05e47aa0dd0617d33 |
| Mirror target | suricata-mirror-target |
| Mirror filter | suricata-http-filter, HTTP hai chiều |
| Mirror session | suricata-http-session, priority 1, VNI 6617414 |
| Sensor interface | ens5 |
| Suricata HOME_NET | 10.20.1.20/32 |
| BPF filter | udp dst port 4789 |
| Ruleset | ET Open và các luật đi kèm; 53.766 luật được nạp |
| Cảnh báo thử nghiệm | SID 2100498 rev 7 |

## 6. Đối chiếu tiến độ theo kiến trúc

| Chức năng | Trạng thái đến cuối Tuần 2 |
|---|---|
| Client truy cập HTTP Web qua IP riêng | Đã xác nhận |
| NLB và target healthy | Đã xác nhận |
| Sensor nhận bản sao VXLAN | Đã xác nhận độc lập bằng tcpdump |
| Suricata giải mã HTTP | Đã xác nhận bằng eve.json |
| Phát hiện mẫu nội bộ bằng signature | Đã xác nhận alert SID 2100498 |
| Gửi alert lên CloudWatch Logs | Chưa thực hiện tích hợp |
| Lưu và đối chiếu alert trên S3 | Chưa thực hiện tích hợp |
| IaC và giám sát vận hành | Tiếp tục Tuần 3 |
| Benchmark tỷ lệ/phản hồi phát hiện | Chưa đánh giá đầy đủ |

CloudWatch log group và S3 bucket đã được chuẩn bị ở Tuần 1, nhưng không được coi là đã tích hợp khi chưa nhìn thấy sự kiện IDS tương ứng tại đích.

## 7. Hướng tiếp tục Tuần 3

```mermaid
flowchart LR
    A["Suricata eve.json"] --> B["Thu thập và gửi log"]
    B --> C["CloudWatch Logs"]
    B --> D["Amazon S3"]
    C --> E["Đối chiếu alert"]
    D --> E
    A --> E
```

Đây là sơ đồ mục tiêu, chưa cố định cơ chế vận chuyển log cụ thể. Khi triển khai cần chọn cơ chế dùng quyền LabRole được cấp, kiểm tra kết nối HTTPS, lưu trữ an toàn, lọc trường và đối chiếu SID, flow_id, timestamp giữa log nguồn và nơi lưu trữ.

## 8. Liên kết tài liệu

- [Báo cáo Tuần 2](report.md)
- [EC2, ENI và HTTP](ec2-http.md)
- [Suricata IDS](suricata-ids.md)
- [NLB và Traffic Mirroring](nlb-traffic-mirroring.md)
- [Kiểm thử IDS](ids-validation.md)
- [Xử lý sự cố](troubleshooting.md)
- [AWS – How Traffic Mirroring works](https://docs.aws.amazon.com/vpc/latest/mirroring/traffic-mirroring-how-it-works.html)
- [AWS – Network Load Balancer target groups](https://docs.aws.amazon.com/elasticloadbalancing/latest/network/load-balancer-target-groups.html)

Các sơ đồ Mermaid là sơ đồ tự xây dựng dựa trên cấu hình và kết quả thực tế, có hỗ trợ của ChatGPT trong việc tổng hợp lý thuyết, diễn giải và trình bày. Không thay thế ảnh minh chứng AWS.
