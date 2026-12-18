# EC2, ENI và kiểm tra kết nối HTTP

> Tài liệu kỹ thuật Tuần 2 – Suricata IDS với VPC Traffic Mirroring.  
> Phạm vi: giải thích cách triển khai ba EC2 và đường truyền HTTP gốc trước khi sao chép lưu lượng.

## 1. Các khái niệm cần nắm

| Khái niệm | Giải thích | Vai trò trong đồ án |
|---|---|---|
| Amazon EC2 | Máy chủ ảo trên AWS. | Chạy Client, Web Server và Sensor. |
| AMI | Ảnh hệ điều hành và cấu hình khởi tạo EC2. | Amazon Linux 2023 cho Client/Web; Ubuntu 24.04 cho Sensor. |
| Instance type | Quy định tài nguyên như CPU, RAM và khả năng mạng. | Chọn theo nhu cầu kiểm thử và xử lý ruleset. |
| AWS Nitro System | Kiến trúc phần cứng và phần mềm hỗ trợ ảo hóa EC2. | Chọn dòng EC2 nguồn có hỗ trợ VPC Traffic Mirroring. |
| ENI (Elastic Network Interface) | Interface mạng ảo gắn vào EC2, chứa các thuộc tính như IP riêng và Security Group. | ENI của Web là nguồn sao chép lưu lượng. |
| EBS | Ổ đĩa khối gắn với EC2. | Lưu hệ điều hành, cấu hình, ruleset và log. |
| Security Group | Tường lửa có trạng thái ở mức interface/instance. | Giới hạn đường truyền giữa Client, Web, NLB và Sensor. |
| Session Manager | Công cụ quản trị máy từ xa bằng AWS Systems Manager. | Kết nối terminal mà không cần mở SSH từ Internet trong lab. |

Không phải mọi EC2 đều có thể làm nguồn Traffic Mirroring; cần đối chiếu loại instance với danh sách AWS hỗ trợ và giới hạn Learner Lab. Trong triển khai này, m5.large đã tạo session thành công.

## 2. Tài nguyên thực tế

| EC2 | Loại | OS | Private IP | EBS gp3 | Vai trò |
|---|---|---|---|---:|---|
| suricata-client | t3.micro | Amazon Linux 2023 | 10.20.1.10 | 8 GiB | Phát HTTP request |
| suricata-web | m5.large | Amazon Linux 2023 | 10.20.1.20 | 15 GiB | Nginx, nguồn mirror |
| suricata-sensor | t3.large | Ubuntu 24.04.5 LTS | 10.20.2.20 | 24 GiB | Nhận VXLAN, chạy Suricata |

Ba EC2 cùng Region us-east-1 và AZ us-east-1a. Tổng cộng 6 vCPU và 47 GiB EBS, trong giới hạn số lượng instance, vCPU và dung lượng EBS của lab.

- VPC: 10.20.0.0/16.
- Application subnet: 10.20.1.0/24.
- Monitoring subnet: 10.20.2.0/24.
- Public IPv4 được bật trên các EC2 để hỗ trợ quản trị và tải phần mềm trong buổi lab; phép thử HTTP đi qua IP riêng.
- LabInstanceProfile được sử dụng theo quyền được cấp của Learner Lab.

## 3. Luồng kết nối Client – Web

```mermaid
flowchart LR
    subgraph VPC["VPC 10.20.0.0/16"]
        subgraph APP["Application subnet 10.20.1.0/24"]
            C["Client<br/>10.20.1.10"]
            W["Web / Nginx<br/>10.20.1.20:80"]
        end
        subgraph MON["Monitoring subnet 10.20.2.0/24"]
            S["Suricata Sensor<br/>10.20.2.20"]
        end
        C -->|"HTTP request - TCP 80"| W
        W -->|"HTTP response"| C
        W -.->|"Bản sao, qua NLB"| S
    end
```

Web Server nhận request và trả response trực tiếp cho Client. Sensor không phải thiết bị trung gian trong đường truyền HTTP gốc.

### Lý do sử dụng địa chỉ IP riêng

Client và Web nằm trong cùng VPC nên có thể sử dụng tuyến local và không cần đi qua Internet Gateway để trao đổi HTTP. Việc dùng private IP cũng giúp giới hạn bài kiểm thử ở mạng nội bộ.

WebSG cho phép TCP 80 từ ClientSG. ClientSG cho phép TCP 80 tới 10.20.1.20/32. Security Group có trạng thái nên phản hồi của kết nối đã được phép không cần thêm một inbound rule riêng cho Client.

## 4. Nginx và giao thức HTTP

Nginx là phần mềm Web Server. Trong lab, Nginx phục vụ trang HTML và hai file văn bản để tạo dữ liệu có thể kiểm thử lặp lại.

HTTP chạy ở tầng ứng dụng trên TCP. Với HTTP không mã hóa của bài lab, Sensor có thể đọc nội dung khi giải mã và tái lắp ráp lưu lượng.

```mermaid
sequenceDiagram
    participant C as Client
    participant W as Web Server
    C->>W: SYN
    W->>C: SYN ACK
    C->>W: ACK
    C->>W: HTTP GET /
    W->>C: HTTP 200 OK + nội dung
    Note over C,W: Đóng kết nối bằng FIN/ACK khi thích hợp
```

Kết nối mẫu: Client sử dụng cổng nguồn tạm thời 50836, gửi tới Web cổng 80. Khi Web trả lời, IP và cổng được đảo chiều. Đây là cơ sở để cấu hình Mirror Filter trong [nlb-traffic-mirroring.md](nlb-traffic-mirroring.md).

## 5. Kiểm tra đã thực hiện

Trên Web Server:

```bash
sudo systemctl status nginx --no-pager
sudo ss -lntp | grep ':80'
curl -I http://127.0.0.1/
```

Trên Client:

```bash
curl -i --connect-timeout 5 http://10.20.1.20/
```

Kết quả ghi nhận trong lần triển khai:

- Web: Nginx 1.30.8, active (running), TCP 80 lắng nghe.
- Client: HTTP 200 OK, IP nguồn 10.20.1.10, IP đích 10.20.1.20.
- Một lần đo có response time 0,000700 s; đây chỉ là giá trị của một request, không phải benchmark.

Lưu ý: HTTP 200 chỉ chứng minh Web phản hồi thành công trong lần kiểm thử, chưa chứng minh Traffic Mirroring hoặc IDS hoạt động. Hai chức năng đó được kiểm tra riêng.
