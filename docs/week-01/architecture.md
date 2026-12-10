# Kiến trúc Suricata IDS trên AWS

**Phạm vi** · Thiết kế v1 của Phase 1, dùng cho checkpoint Week 1  
**Tài liệu liên quan** · [Cấu hình nền](./foundation.md) · [Dịch vụ AWS](./services.md) · [Báo cáo Week 1](./report.md)

Đồ án quan sát lưu lượng HTTP giữa máy kiểm thử và máy web. VPC Traffic Mirroring sao chép lưu lượng tại ENI của máy web và gửi bản sao qua Network Load Balancer (NLB) nội bộ đến Suricata. Cảm biến dùng bộ luật ET Open để phát hiện mẫu lưu lượng và ghi sự kiện vào `eve.json`.

## 1. Sơ đồ triển khai

**Region `us-east-1` · Hai subnet cùng một Availability Zone theo thiết kế**

```mermaid
flowchart LR
    subgraph VPC["suricata-vpc · 10.20.0.0/16"]
        subgraph APP["Subnet ứng dụng · 10.20.1.0/24"]
            Client["EC2 kiểm thử · 10.20.1.10"]
            Web["EC2 web Nitro · 10.20.1.20"]
        end

        subgraph MON["Subnet giám sát · 10.20.2.0/24"]
            NLB["NLB nội bộ"]
            Sensor["EC2 Suricata · 10.20.2.20"]
        end
    end

    subgraph LOGS["Tra cứu và lưu cảnh báo"]
        CW["CloudWatch Logs"]
        S3["Amazon S3"]
    end

    Client -->|"HTTP · TCP 80"| Web
    Web -->|"Bản sao từ ENI · UDP 4789"| NLB
    NLB -->|"VXLAN · UDP 4789"| Sensor
    NLB -.->|"HTTP /health · TCP 8081"| Sensor
    Sensor -->|"CloudWatch Agent · HTTPS 443"| CW
    Sensor -->|"Tải theo lô · HTTPS 443"| S3

    classDef appNode fill:#ffffff,stroke:#94a3b8,color:#172b3d
    classDef monitorNode fill:#ffffff,stroke:#7c9fc9,color:#204b80
    classDef logNode fill:#ffffff,stroke:#81b4a4,color:#145749

    class Client,Web appNode
    class NLB,Sensor monitorNode
    class CW,S3 logNode

    style VPC fill:#fafbfc,stroke:#a7b4c2,color:#172b3d
    style APP fill:#f0f3f6,stroke:#becad6,color:#172b3d
    style MON fill:#eaf1fa,stroke:#a0b6d0,color:#204b80
    style LOGS fill:#edf7f3,stroke:#a9cdbf,color:#145749

    linkStyle 1,2 stroke:#245fa5,stroke-width:2px
    linkStyle 3 stroke:#64748b
    linkStyle 4,5 stroke:#176d5d,stroke-width:2px
```

- **HTTP gốc.** Máy kiểm thử gọi thẳng máy web qua TCP `80`. Phản hồi quay về trên cùng kết nối.
- **Giám sát.** Bản sao lưu lượng được đóng gói VXLAN và chuyển tới cảm biến qua NLB trên UDP `4789`. Đường nét đứt là health check riêng của NLB tới `/health` trên TCP `8081`.
- **Cảnh báo.** CloudWatch Agent gửi sự kiện từ `eve.json` lên CloudWatch Logs để tra cứu. Một tác vụ riêng tải các tệp cảnh báo lên S3 theo lô.

Địa chỉ riêng của EC2 là giá trị dự kiến. Phương án kết nối HTTPS từ cảm biến đến CloudWatch Logs và S3 sẽ được chốt khi tạo EC2.

## 2. Luồng gói tin nhìn từ ENI web

```mermaid
sequenceDiagram
    participant C as EC2 kiểm thử
    participant W as EC2 web và ENI nguồn
    participant N as NLB nội bộ
    participant S as EC2 Suricata

    C->>W: Yêu cầu HTTP, TCP đích 80
    W-->>N: Bản sao yêu cầu, VXLAN UDP 4789
    N-->>S: Chuyển bản sao yêu cầu

    W->>C: Phản hồi HTTP, TCP nguồn 80
    W-->>N: Bản sao phản hồi, VXLAN UDP 4789
    N-->>S: Chuyển bản sao phản hồi

    Note over S: Giải mã VXLAN, kiểm tra ET Open và ghi eve.json
```

VPC Traffic Mirroring thực hiện việc sao chép tại ENI của máy web. Trong sơ đồ tuần tự, nét đứt biểu thị đường đi của bản sao.

| Thành phần | Thiết kế của đồ án |
| --- | --- |
| **Source** | ENI của EC2 web tại `10.20.1.20`. |
| **Filter vào** | Chọn yêu cầu từ `10.20.1.10` đến `10.20.1.20`, với cổng TCP **đích** là `80`. |
| **Filter ra** | Chọn phản hồi từ `10.20.1.20` về `10.20.1.10`, với cổng TCP **nguồn** là `80`. |
| **Target** | NLB nội bộ có listener UDP `4789`. |
| **Cảm biến** | Nhận bản sao từ NLB, giải mã VXLAN và phân tích gói bên trong. |

Trạng thái target `Healthy` cho biết endpoint đã vượt qua health check. Để nghiệm thu nhánh giám sát, cần kiểm tra thêm cảm biến có nhận gói mirror và ghi được cảnh báo trong `eve.json`.

## 3. Lý do chọn kiến trúc

| Quyết định | Lý do và giới hạn |
| --- | --- |
| **Một VPC, hai subnet cùng một AZ** | Tách phần ứng dụng và phần giám sát để dễ quản lý cấu hình. Với một AZ và một cảm biến, luồng giám sát có thể gián đoạn nếu AZ hoặc cảm biến gặp sự cố. |
| **Mirror tại ENI của máy web** | Quan sát yêu cầu đến và phản hồi đi tại cùng một điểm. Máy kiểm thử vẫn gọi trực tiếp máy web. |
| **NLB nội bộ làm đích mirror** | Listener UDP nhận bản sao VXLAN trong mạng riêng. Target group xác định cảm biến nhận gói và theo dõi tình trạng endpoint qua health check. |
| **Lọc theo cặp địa chỉ và chiều của TCP `80`** | Giữ cả yêu cầu và phản hồi HTTP trong phạm vi kiểm thử. |
| **Security Group theo vai trò** | `ClientSG` khởi tạo kết nối HTTP, `WebSG` nhận kết nối, `NlbSG` xử lý luồng mirror và `SensorSG` nhận lưu lượng từ NLB. Xem rule cụ thể trong [cấu hình nền](./foundation.md). |
| **Suricata chạy trên EC2 riêng** | Cảm biến có tài nguyên riêng để giải mã và phân tích bản sao. Bộ luật ET Open cho phép đối chiếu cảnh báo với chữ ký đã khớp. |
| **CloudWatch Logs và S3** | CloudWatch Logs phục vụ tra cứu theo thời điểm. S3 giữ tệp để tải về và đối chiếu. Cảm biến dự kiến dùng `LabInstanceProfile` của Learner Lab. |