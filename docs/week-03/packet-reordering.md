
# Phân tích và khắc phục TCP Packet Reordering

- Sinh viên: Nguyễn Trọng Thức – 24110349
- Dự án: Suricata IDS với VPC Traffic Mirroring
- Thời gian thực hiện: 23/12/2026
- Khu vực AWS: us-east-1
- Phiên bản Suricata: 8.0.9

## 1. Mục tiêu

Trong tuần 2, hệ thống Suricata IDS đã nhận được bản sao lưu lượng thông qua Network Load Balancer (NLB) và phát hiện được mẫu kiểm thử bằng bộ luật ET Open.

Tuy nhiên, một số gói TCP đến Sensor không đúng thứ tự, ảnh hưởng đến quá trình tái tạo TCP Stream, phân tích HTTP và thời điểm sinh cảnh báo.

Theo nhận xét của GVHD, tuần 3 thực hiện phân tích nguyên nhân và thử nghiệm giải pháp khắc phục thay vì sử dụng khoảng nghỉ giữa các HTTP request.

## 2. Cơ sở lý thuyết

### 2.1. TCP Packet Reordering

Packet Reordering là hiện tượng các gói tin được quan sát theo thứ tự khác với trình tự truyền ban đầu.

Trong TCP, Sequence Number và Acknowledgment Number được sử dụng để quản lý thứ tự dữ liệu và xác nhận dữ liệu đã nhận.

Đối với hệ thống IDS, việc nhận gói sai thứ tự có thể ảnh hưởng đến:

- Quá trình thiết lập trạng thái kết nối TCP.
- Khả năng tái tạo TCP Stream.
- Khả năng nhận diện giao thức tầng ứng dụng.
- Thời điểm phát hiện và ghi nhận cảnh báo.

### 2.2. Ảnh hưởng của NLB

Theo tài liệu AWS, khi sử dụng Network Load Balancer hoặc Gateway Load Balancer Endpoint làm Traffic Mirror Target, bản sao gói tin có thể được chuyển đến sai thứ tự.

AWS khuyến nghị sử dụng Network Interface trực tiếp nếu thiết bị giám sát không xử lý tốt các gói tin sai thứ tự.

Tài liệu tham khảo:
https://docs.aws.amazon.com/vpc/latest/mirroring/traffic-mirroring-targets.html

## 3. Kiến trúc trước và sau khi thay đổi

### 3.1. Kiến trúc sử dụng NLB

~~~mermaid
flowchart LR
    C["EC2 Client<br/>10.20.1.10"]
    W["EC2 Web<br/>10.20.1.20"]
    N["Internal NLB<br/>UDP 4789"]
    S["Suricata Sensor<br/>10.20.2.20"]

    C -->|HTTP TCP 80| W
    W -->|Traffic Mirroring - VXLAN| N
    N -->|UDP 4789| S
~~~

### 3.2. Kiến trúc thử nghiệm Direct ENI

~~~mermaid
flowchart LR
    C["EC2 Client<br/>10.20.1.10"]
    W["EC2 Web<br/>10.20.1.20"]
    E["Sensor ENI<br/>10.20.2.20"]
    S["Suricata IDS"]

    C -->|HTTP TCP 80| W
    W -->|Traffic Mirroring - VXLAN UDP 4789| E
    E --> S
~~~

Giải pháp thay thế NLB bằng Network Interface của Sensor trong đường truyền bản sao lưu lượng.

NLB và Mirror Target cũ vẫn được giữ lại để phục vụ đối chứng và khôi phục cấu hình khi cần thiết.

## 4. Cấu hình triển khai

| Thông số | Giá trị |
| --- | --- |
| Mirror Session | suricata-http-session |
| Session ID | tms-0830e987fc12721c6 |
| Source ENI | eni-05e47aa0dd0617d33 |
| Mirror Target cũ | tmt-0ece8068afc837136 |
| Mirror Target mới | tmt-07b771fe2ada58633 |
| Target Name | suricata-eni-target |
| Destination ENI | eni-029dc665bb49ac33c |
| Filter ID | tmf-0572fc342cdceaa00 |
| VNI | 6617414 |
| Session Number | 1 |
| Packet Length | 8500 |

Bổ sung inbound rule UDP 4789 từ địa chỉ 10.20.1.20/32 vào SensorSG.

Giữ nguyên Mirror Filter, Mirror Session, VNI và cấu hình Suricata trong quá trình kiểm thử.

## 5. Phương pháp kiểm thử

Thực hiện ba lượt kiểm thử:

1. Baseline qua NLB với 10 HTTP request.
2. Direct ENI với 10 HTTP request.
3. Direct ENI mở rộng với 30 HTTP request.

Các request sử dụng cùng mẫu kiểm thử positive.txt và không sử dụng khoảng nghỉ giữa các request.

Công cụ sử dụng:

- curl: tạo lưu lượng HTTP.
- tcpdump: thu thập và phân tích PCAP.
- jq: truy vấn HTTP Event và Alert trong eve.json.
- Python: chuẩn hóa và đối chiếu dữ liệu TCP.
- SHA-256: kiểm tra sự trùng khớp của dữ liệu đã chuẩn hóa.

## 6. Kết quả thực nghiệm

| Tiêu chí | NLB | Direct ENI | Direct ENI mở rộng |
| --- | ---: | ---: | ---: |
| Số HTTP request | 10 | 10 | 30 |
| HTTP 200 trên Client | 10 | 10 | 30 |
| Gói tin thu được tại Sensor | 100 | 100 | 300 |
| Kernel drop | 0 | 0 | 0 |
| Luồng TCP đúng thứ tự | 3 | 9 | 30 |
| Luồng TCP sai thứ tự | 7 | 1 | 0 |
| Tỷ lệ sai thứ tự | 70% | 10% | 0% |
| HTTP Event tức thời | 5 | 9 | 30 |
| Tổng HTTP Event ghi nhận | 7 | 9 | 30 |
| Alert từ VXLAN | 6 | 10 | 30 |
| Alert sau Flow Timeout | 4 | 0 | 0 |
| Tổng Alert SID 2100498 | 10 | 10 | 30 |

### 6.1. Kết quả tổng hợp Direct ENI

Qua hai lượt kiểm thử Direct ENI:

- Tổng số HTTP request: 40.
- Luồng TCP đúng thứ tự: 39/40.
- Luồng TCP sai thứ tự: 1/40.
- Tỷ lệ sai thứ tự: 2,5%.
- HTTP Event ghi nhận: 39/40.
- Alert SID 2100498: 40/40.
- Alert phải chờ Flow Timeout: 0.

### 6.2. Phân tích trường hợp bất thường

Trong lượt Direct ENI đầu tiên, kết nối có Source Port 58136 vẫn xuất hiện sai thứ tự.

Flow ID: 2207934303420746.

Suricata ghi nhận hai cảnh báo:

- SID 2210044: SURICATA STREAM Packet with invalid timestamp.
- SID 2100498: GPL ATTACK_RESPONSE id check returned root.

Suricata vẫn phát hiện được mẫu kiểm thử, nhưng không ghi nhận HTTP Event tương ứng trong log đã kiểm tra.

Kết quả này cho thấy việc sử dụng Direct ENI làm giảm hiện tượng Packet Reordering nhưng chưa đủ cơ sở để khẳng định lỗi được loại bỏ hoàn toàn trong mọi điều kiện.

## 7. Kiểm thử đối chứng giữa Web và Sensor

Tiến hành bắt gói đồng thời trên Web Server và Suricata Sensor trong lượt kiểm thử 30 HTTP request.

| Tiêu chí | Web Server | Sensor |
| --- | ---: | ---: |
| Network interface | ens5 | ens5 |
| Packets captured | 300 | 300 |
| Packets dropped by kernel | 0 | 0 |
| TCP Flows | 30 | 30 |
| TCP đúng thứ tự | 30 | 30 |

Hai file PCAP được giải mã bằng tcpdump với tùy chọn -S để hiển thị Sequence Number tuyệt đối.

Dữ liệu trích xuất gồm:

- IP và Port nguồn, đích.
- TCP Flags.
- Sequence Number.
- Acknowledgment Number.
- TCP Payload Length.

Dữ liệu được nhóm theo Source Port của Client và giữ nguyên thứ tự gói trong từng luồng.

SHA-256 của dữ liệu chuẩn hóa trên cả hai máy:

`b1130514dec2a53c594b8b571d91ee6e1f807f70faca181e724f9daf827fbedb`

Kết quả: dữ liệu TCP đã trích xuất trên Web và Sensor trùng khớp đối với 30 luồng và 300 gói.

Phép đối chiếu không bao gồm toàn bộ nội dung payload, TCP options hoặc thứ tự xen kẽ giữa các luồng khác nhau.

## 8. Đánh giá giải pháp

### Ưu điểm

- Loại bỏ NLB khỏi đường truyền bản sao lưu lượng.
- Giảm tỷ lệ luồng sai thứ tự trong các lượt kiểm thử.
- Cải thiện khả năng phân tích HTTP của Suricata.
- Tăng tỷ lệ cảnh báo không phải chờ Flow Timeout.
- Không cần sử dụng khoảng nghỉ giữa các HTTP request.
- Phù hợp với mô hình một Sensor trong AWS Learner Lab.

### Hạn chế

- Direct ENI phụ thuộc trực tiếp vào một Sensor.
- Khả năng mở rộng và tính sẵn sàng thấp hơn mô hình NLB nhiều Sensor.
- Số lượng kiểm thử còn giới hạn.
- Chưa xác định chính xác nguyên nhân của trường hợp sai thứ tự còn lại.
- Chưa thể đảm bảo Packet Reordering không tái diễn trong môi trường tải lớn.

## 9. Minh chứng

Thư mục lưu minh chứng:

`evidence/week-03/packet-reordering/screenshots/`

| Nhóm ảnh | Nội dung |
| --- | --- |
| 01–07 | Kiểm tra baseline NLB |
| 08–12 | Cấu hình và chuyển sang Direct ENI |
| 13–19 | Kiểm thử Direct ENI và phân tích luồng bất thường |
| 20–24 | Kiểm thử đối chứng Web và Sensor |
| 25–27 | HTTP Event và Alert của 30 request |
| 28–29 | Đối chiếu Sequence Number, ACK và SHA-256 |

Các file PCAP gốc được sử dụng để phân tích trong môi trường lab, không đưa vào GitHub.

## 10. Kết luận

Việc chuyển Traffic Mirror Target từ NLB sang Direct ENI giúp cải thiện đáng kể thứ tự gói TCP và khả năng ghi nhận cảnh báo của Suricata trong các lượt kiểm thử.

Ở lượt kiểm thử mở rộng với 30 request liên tục, toàn bộ 30 luồng TCP được quan sát đúng thứ tự, Suricata ghi nhận đầy đủ 30 HTTP Event và 30 cảnh báo SID 2100498 mà không cần chờ Flow Timeout.

Phương pháp đối chiếu SHA-256 xác nhận các trường TCP đã chuẩn hóa trên Web Server và Sensor trùng khớp.

Giải pháp đáp ứng mục tiêu cải thiện chức năng IDS trong phạm vi lab. Tuy nhiên, cần tiếp tục đánh giá ở quy mô lớn hơn để xác định độ ổn định và nguyên nhân của các trường hợp Packet Reordering còn lại.
