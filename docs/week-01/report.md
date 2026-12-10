# Suricata IDS với AWS VPC Traffic Mirroring

Đồ án môn **Cloud Computing đợt 2, HK1 2026–2027** thuộc nhóm đề tài **Security & Compliance**.
Giảng viên hướng dẫn: **Huỳnh Xuân Phụng**.


**Mục tiêu**: Dùng Suricata để kiểm tra bản sao lưu lượng HTTP của một EC2 web. Khi lưu lượng khớp chữ ký trong bộ luật ET Open, Suricata ghi cảnh báo để tra cứu trên CloudWatch Logs và lưu tệp trên S3.
## 1. Study The Services - Các dịch vụ sử dụng trong bài lab

| Dịch vụ AWS | Vai trò trong bài lab |
| --- | --- |
| **Amazon VPC** | Tạo mạng riêng với hai subnet cho ứng dụng và giám sát. Route table định tuyến lưu lượng, còn Security Groups kiểm soát kết nối giữa các thành phần. |
| **Amazon EC2** | Chạy ba máy ảo gồm máy chủ web, máy tạo lưu lượng kiểm thử và máy cảm biến Suricata. Máy chủ web dùng loại EC2 Nitro hỗ trợ Traffic Mirroring. |
| **VPC Traffic Mirroring** | Sao chép lưu lượng được chọn trên ENI của máy chủ web và gửi bản sao đến đích giám sát dưới dạng VXLAN. |
| **Elastic Load Balancing (Network Load Balancer)** | Dùng NLB nội bộ làm đích mirror và chuyển tiếp bản sao lưu lượng qua UDP 4789 đến cảm biến Suricata. |
| **AWS IAM** | Sử dụng `LabRole` và `LabInstanceProfile` có sẵn trong Learner Lab để cấp quyền cho EC2 cảm biến ghi log lên CloudWatch và S3. |
| **Amazon CloudWatch Logs** | Thu nhận và tra cứu cảnh báo Suricata do CloudWatch Agent gửi lên. |
| **Amazon S3** | Lưu các tệp cảnh báo và minh chứng kiểm thử trong bucket riêng tư. |
| **AWS CloudFormation** | Dự kiến dùng hai file cấu hình để tạo lại hạ tầng tuần 1: một file cho phần mạng và một file cho phần lưu trữ. Các tài nguyên hỗ trợ tag sẽ được gắn `Project` và `Owner`. | 


**Công cụ phát hiện:** Suricata chạy trên EC2 cảm biến và sử dụng bộ luật **Emerging Threats Open (ET Open)** để phát hiện lưu lượng khớp chữ ký. Cảnh báo được ghi dưới dạng EVE JSON.

## 2. Thiết kế kiến trúc Phase 1

Dùng Region `us-east-1`. Trong VPC, đặt subnet ứng dụng và subnet giám sát cùng một Availability Zone (AZ). Theo thiết kế, subnet giám sát sẽ chứa một cảm biến Suricata.
![Sơ đồ kiến trúc Suricata IDS trên AWS](./Suricata-IDS-AWS-Architecture-Phase1.png)

### Bố trí tài nguyên

| Thành phần | Đề xuất | Vai trò |
| --- | --- | --- |
| AWS Region và AZ | `us-east-1` mặc định, có thể dùng `us-west-2` theo Learner Lab. Chọn một AZ trong Region đã dùng. | Giữ mô hình nhỏ để dựng và kiểm thử trong lab. Một AZ và một cảm biến tạo điểm gián đoạn giám sát nếu AZ hoặc cảm biến gặp lỗi. |
| Amazon VPC | CIDR `10.20.0.0/16` | Mạng riêng kết nối subnet ứng dụng và subnet giám sát bằng route nội bộ. |
| Subnet ứng dụng | `10.20.1.0/24` | EC2 kiểm thử dùng `10.20.1.10`. EC2 web Nitro dự kiến dùng `m5.large` với IP `10.20.1.20`. ENI của máy web là nguồn mirror. |
| Subnet giám sát | `10.20.2.0/24` | NLB nội bộ nhận bản sao trên UDP `4789`. EC2 Suricata dùng IP `10.20.2.20`, đăng ký vào target group UDP. |
| Quyền EC2 | `LabInstanceProfile` chứa `LabRole` | Gắn profile sẵn có cho cảm biến. Kiểm tra quyền ghi log và object từ chính EC2 khi triển khai. |
| CloudWatch Logs và S3 | Cùng Region, nằm ngoài khung VPC trên sơ đồ | CloudWatch Agent gửi cảnh báo để truy vấn. Tác vụ trên cảm biến gửi tệp cảnh báo đã đóng theo lô vào bucket riêng tư. |
| Tags | `Project=SuricataIDS`, `Owner=24110349` | Nhận diện tài nguyên của bài lab để kiểm kê, đối chiếu chi phí và dọn sau buổi thực hành. |

### Luồng lưu lượng và cổng

```mermaid
flowchart TD
    Client["EC2 kiểm thử · 10.20.1.10 · ClientSG"]
    Web["EC2 web Nitro · 10.20.1.20 · WebSG"]
    NLB["NLB nội bộ · Mirror target · NlbSG"]
    Sensor["EC2 Suricata · 10.20.2.20 · SensorSG · ET Open"]
    Eve["Cảnh báo trong eve.json"]
    CW["CloudWatch Logs"]
    S3["Amazon S3"]

    Client <-->|"HTTP qua IP riêng · TCP 80"| Web
    Web -.->|"ENI nguồn · Mirror session · VXLAN UDP 4789"| NLB
    NLB -->|"Listener và target group · UDP 4789"| Sensor
    NLB -.->|"Health check HTTP /health · TCP 8081"| Sensor
    Sensor --> Eve
    Eve -->|"CloudWatch Agent · HTTPS 443"| CW
    Eve -->|"Tải tệp theo lô · HTTPS 443"| S3

    linkStyle 1,2 stroke:#af491d,stroke-width:2px
    linkStyle 3 stroke:#66798c,stroke-width:2px
    linkStyle 5,6 stroke:#14758a,stroke-width:2px
```
### Luồng lưu lượng và cấu hình dự kiến

| Luồng | Cấu hình |
| --- | --- |
| EC2 kiểm thử → EC2 web | Gửi yêu cầu HTTP qua IP riêng. `WebSG` cho phép TCP `80` từ `ClientSG`. |
| ENI của EC2 web → NLB nội bộ | Mirror session liên kết ENI web (**source**), NLB nội bộ (**target**) và **filter**. Theo góc nhìn của ENI web, inbound chọn yêu cầu từ client có TCP **đích** `80`, còn outbound chọn phản hồi về client có TCP **nguồn** `80`. Bản sao được đóng gói VXLAN và gửi qua UDP `4789`. `NlbSG` cho phép cổng này từ IP riêng của máy web. |
| NLB → EC2 Suricata | Listener và target group dùng UDP `4789`. NLB kiểm tra `/health` qua HTTP trên TCP `8081`. `SensorSG` cho phép hai cổng tương ứng từ `NlbSG`. |
| EC2 Suricata → CloudWatch Logs và Amazon S3 | Suricata ghi sự kiện vào `eve.json`. CloudWatch Agent gửi log lên CloudWatch Logs, còn tác vụ tải theo lô lưu tệp cảnh báo lên S3. Cả hai luồng dùng HTTPS. |

**Cách kiểm tra khi triển khai:** 

1. Xem NLB có nhận được phản hồi từ `/health` trên cảm biến hay không.
2. Xác nhận cảm biến nhận được gói mirror và Suricata ghi sự kiện `event_type: alert` vào `eve.json` khi lưu lượng kiểm thử khớp luật.
3. Đối chiếu cảnh báo trên CloudWatch Logs và trong tệp lưu ở S3 theo `timestamp`, `flow_id` và `alert.signature_id` (SID).

### Suricata và ET Open
- **IDS và IPS**: IDS quan sát và sinh cảnh báo. IPS có thể chặn gói khi được triển khai trên đường truyền. Đồ án dùng Suricata ở chế độ IDS để phân tích bản sao.
- **AF_PACKET**: Cơ chế bắt gói trên Linux. Khi cấu hình Suricata, chọn đúng interface của cảm biến nhận lưu lượng mirror.
- **VXLAN**: Suricata cần giải mã được lớp VXLAN để đọc gói HTTP bên trong. Kiểm tra cấu hình decoder của phiên bản Suricata thực tế khi triển khai.
- **ET Open**: Bộ luật chữ ký dùng để phát hiện lưu lượng khớp mẫu. Dùng `suricata-update` để tải và cập nhật luật.
- **`eve.json`**: Tệp sự kiện JSON của Suricata. Khi đối chiếu cảnh báo, xem `event_type`, `timestamp`, `flow_id` và `alert.signature_id` (SID).


## 3. Kết quả dựng hạ tầng trên AWS Learner Lab

| Hạng mục | Kết quả thực tế |
| --- | --- |
| VPC | `suricata-vpc`, CIDR `10.20.0.0/16`, Region `us-east-1` |
| Subnet | Ứng dụng `10.20.1.0/24` và giám sát `10.20.2.0/24`, cùng một AZ theo cấu hình lab |
| Định tuyến | Hai subnet dùng `suricata-rt`, có route `local` và route mặc định tới `suricata-igw` |
| Security Groups | Đã chuẩn bị `ClientSG`, `WebSG`, `NlbSG` và `SensorSG` |
| IAM | Đã xác nhận `LabRole` liên kết với `LabInstanceProfile` có sẵn |
| S3 | Bucket `suricata-evidence-24110349`. Tải lên và tải lại `week1-test.txt` thành công, nội dung trùng bản gốc. |
| CloudWatch Logs | `/aws/lab/suricata-ids/alerts`, lớp Standard, retention 2 tháng |
| Tags | Quy ước `Project=SuricataIDS` và `Owner=24110349` cho tài nguyên tự tạo có hỗ trợ tag |

## 4.Minh chứng và worklog

- Ảnh Week 1 lưu trong `evidence/week-01/foundation/`. Đối chiếu tên tài nguyên, Account ID, Region và thời gian theo yêu cầu môn học.
- Có dụng AI để tham khảo cách hoạt động của dịch vụ, soạn ghi chú, hỗ trợ vẽ sơ đồ.

### Worklog Week 1


**Thời gian ghi nhận:** 08/12/2026 – 10/12/2026  
**Sinh viên:** Nguyễn Trọng Thức – 24110349

| Ngày | Công việc đã làm | Số giờ (ước tính) | Dịch vụ / tài nguyên AWS | Minh chứng | Vấn đề và cách xử lý |
| --- | --- | ---: | --- | --- | --- |
| 08/12/2026 | Đọc tài liệu AWS Academy và ghi chú vai trò của từng dịch vụ trong đồ án Suricata IDS. | 2,5 | VPC, EC2, Traffic Mirroring, NLB, CloudWatch Logs, S3 | [Tìm hiểu dịch vụ AWS](./services.md) | Nội dung khái niệm dễ lặp với báo cáo. Đưa phần giải thích dịch vụ vào `services.md` và giữ lý do lựa chọn trong báo cáo. |
| 09/12/2026 | Thiết kế kiến trúc Phase 1, bố trí subnet, EC2 và NLB, rồi vẽ sơ đồ luồng lưu lượng. | 3,0 | VPC, EC2, NLB, Traffic Mirroring | [Sơ đồ kiến trúc Phase 1](./Suricata-IDS-AWS-Architecture-Phase1.png) | Cần phân biệt yêu cầu HTTP gốc và gói mirror. Vẽ riêng luồng client gọi web và luồng bản sao từ ENI web qua NLB đến cảm biến. |
| 10/12/2026 | Tạo VPC, subnet, route table và Security Groups trên Learner Lab. Kiểm tra `LabRole` và `LabInstanceProfile`. | 2,5 | VPC, subnet, route table, IGW, Security Groups, IAM | [Cấu hình nền](./foundation.md) · [Ảnh hạ tầng](../../evidence/week-01/foundation/) | Ảnh lúc tạo `WebSG` hiển thị outbound `All traffic`. Đã ghi mục cần kiểm tra lại rule sau khi lưu trong `foundation.md`. |
| 10/12/2026 | Tạo bucket S3 và CloudWatch log group, gắn tag. Tải lên rồi tải xuống `week1-test.txt` để kiểm tra nội dung. | 1,5 | Amazon S3, CloudWatch Logs | [Ảnh kiểm tra S3 và CloudWatch](../../evidence/week-01/foundation/) | Tệp tải xuống trùng với bản gốc. Log group trên console giữ log 2 tháng, còn template mẫu đặt 7 ngày. Đã ghi rõ giá trị của từng cấu hình trong `foundation.md`. |
| 10/12/2026 | Sắp xếp ảnh minh chứng và cập nhật báo cáo Week 1. | 1,5 | Báo cáo và ảnh minh chứng | [Báo cáo Week 1](./report.md) · [Thư mục minh chứng](../../evidence/week-01/foundation/) | Hai bảng kết quả trong bản nháp bị lặp. Giữ một bảng kết quả và dẫn sang `foundation.md` để xem thông số chi tiết. |
| | **Tổng số giờ Week 1 (ước tính)** | **11,0** | | | |


### 5. Kế hoạch Tuần 2 – Triển khai và kiểm tra chức năng chính

**Mục tiêu:** Xác nhận lần lượt máy kiểm thử truy cập được web qua IP riêng, cảm biến nhận được bản sao lưu lượng và Suricata ghi được cảnh báo trong bài kiểm thử nội bộ.

| Hạng mục | Công việc dự kiến | Kết quả cần kiểm tra | Giờ dự kiến |
| --- | --- | --- | ---: |
| **Rà soát hạ tầng** | Kiểm tra subnet, định tuyến, rule đã lưu của `WebSG` và các Security Group liên quan. Xác nhận loại EC2 web hỗ trợ Traffic Mirroring và được Learner Lab cho phép. | Chốt subnet, IP riêng dự kiến và Security Group cho từng EC2. | 1,0 |
| **Tạo EC2 và thử HTTP** | Tạo máy kiểm thử, EC2 web loại Nitro hỗ trợ Traffic Mirroring và EC2 cảm biến. Gắn Security Group và tag theo vai trò. | Máy kiểm thử nhận được phản hồi HTTP từ IP riêng của web qua TCP `80`. | 1,5 |
| **Cài đặt Suricata** | Cài Suricata trên cảm biến, cập nhật bộ luật ET Open, kiểm tra cấu hình và chuẩn bị endpoint `/health` trên TCP `8081` cho NLB. | Suricata chạy, bộ luật được nạp và endpoint `/health` phản hồi. | 1,5 |
| **Cấu hình NLB và Traffic Mirroring** | Tạo NLB nội bộ với listener và target group UDP `4789`. Đăng ký cảm biến làm target. Tạo mirror target, filter và session với ENI của EC2 web làm nguồn. Chọn lưu lượng HTTP theo cả hai chiều. | Có ảnh cấu hình listener, target group, mirror filter và mirror session. | 2,0 |
| **Kiểm tra mirror và cảnh báo** | Dùng HTTP thông thường để xác nhận cảm biến nhận bản sao VXLAN. Sau đó dùng mẫu kiểm thử an toàn trong lab để kiểm tra cảnh báo của Suricata. | Lưu riêng minh chứng nhận gói và sự kiện `alert` trong `eve.json`. Nếu có cảnh báo, ghi thời điểm và mã luật. | 1,5 |
| **Tổng hợp và kết thúc phiên lab** | Lưu ảnh console hoặc CLI có Account ID, Region và thời gian. Ghi lỗi, cách xử lý và giờ thực tế vào worklog. Dừng hoặc xóa tài nguyên theo quy định Learner Lab. | Có worklog Tuần 2, bộ ảnh minh chứng và danh sách việc chuyển sang Tuần 3. | 0,5 |
| | **Tổng thời lượng dự kiến** | | **8,0** |


