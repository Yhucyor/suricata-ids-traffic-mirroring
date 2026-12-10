# Week 1 – Cấu hình nền trên AWS Learner Lab

Bảng này ghi thông số cài đặt, kết quả kiểm tra và vị trí kiểm tra trên AWS Console. Sơ đồ và lý do lựa chọn kiến trúc nằm trong [báo cáo Week 1](./report.md). Xem [tìm hiểu dịch vụ](./services.md) khi cần tra khái niệm.

Các tên, CIDR và giá trị tag đã chốt được ghi trực tiếp trong bảng. Những mục còn thiếu bằng chứng cấu hình thực tế được ghi là **chưa có minh chứng**. Các thông số dùng ở Week 2 được ghi là **theo thiết kế**.

Ảnh gốc lưu tại [thư mục minh chứng Week 1](../../evidence/week-01/foundation/).

## Điều kiện trước khi triển khai (Prerequisites)

| Hạng mục | Yêu cầu áp dụng cho đồ án | Thời điểm kiểm tra |
| --- | --- | --- |
| **Tài khoản và Region** | Có phiên AWS Academy Learner Lab đang hoạt động. Rubric cho phép `us-east-1` và `us-west-2`. Đồ án chọn `us-east-1`. | Trước khi tạo tài nguyên |
| **IAM** | Dùng `LabRole` và `LabInstanceProfile` được cấp sẵn. Tuân thủ giới hạn Learner Lab về việc tạo IAM user, group và role. | Xác nhận role/profile vào Week 1. Chọn profile khi tạo EC2 cảm biến. |
| **Repo và tag** | Có repo Git cho sơ đồ v1, tài liệu và worklog. Quy ước `Project=SuricataIDS` và `Owner=24110349` cho các tài nguyên đồ án hỗ trợ tag. | Khi chuẩn bị checkpoint Week 1 |
| **EC2 và EBS** | Dùng EC2 On-Demand, cỡ `nano` đến `large`, tối đa 9 instance đang chạy và 32 vCPU mỗi Region. Chọn nguồn mirror dự kiến `m5.large` sau khi kiểm tra lab cho phép và loại máy hỗ trợ Traffic Mirroring. Dùng `gp3` hoặc `gp2` trong hạn mức EBS 100 GB. | Trước khi tạo EC2 vào Week 2 |
| **Quyền truy cập và ngân sách** | Giữ thông tin đăng nhập AWS, private key, mật khẩu và API key ngoài Git và báo cáo. Theo dõi số dư Learner Lab và dừng hoặc xóa tài nguyên tính phí khi kết thúc các buổi chạy. | Suốt quá trình thực hành |

## 1. Cấu hình mạng

### 1.1. Amazon VPC

| Thông số | Giá trị ghi nhận |
| --- | --- |
| Region | `us-east-1` (N. Virginia) |
| Tên VPC | `suricata-vpc` |
| IPv4 CIDR | `10.20.0.0/16` |

### 1.2. Subnet ứng dụng và subnet giám sát

| Thông số | Subnet ứng dụng | Subnet giám sát |
| --- | --- | --- |
| IPv4 CIDR | `10.20.1.0/24` | `10.20.2.0/24` |
| Availability Zone | Cùng AZ với subnet giám sát theo thiết kế | Cùng AZ với subnet ứng dụng theo thiết kế |
| Auto-assign public IPv4 | Tắt theo thiết kế. Chưa có minh chứng trạng thái thực tế. | Tắt theo thiết kế. Chưa có minh chứng trạng thái thực tế. |

### 1.3. Internet Gateway

| Thông số | Giá trị ghi nhận |
| --- | --- |
| Tên Internet Gateway | `suricata-igw` |
| VPC liên kết | `suricata-vpc`, theo báo cáo Week 1 |

### 1.4. Route table

Bảng định tuyến `suricata-rt` dùng chung cho subnet ứng dụng và subnet giám sát theo báo cáo Week 1.

| Đích IPv4 | Target | Mục đích |
| --- | --- | --- |
| `10.20.0.0/16` | `local` | Định tuyến giữa các IP riêng trong VPC |
| `0.0.0.0/0` | ID của `suricata-igw` | Route mặc định tới Internet Gateway |

## 2. Security Groups

Các bảng dưới đây ghi rule **theo thiết kế**. Dùng ảnh tab **Inbound rules** và **Outbound rules** của nhóm đã tạo làm minh chứng khi nộp.

### 2.1. ClientSG – EC2 kiểm thử

**Dùng cho** EC2 kiểm thử tại IP riêng dự kiến `10.20.1.10`.

| Chiều | Giao thức | Cổng | Nguồn hoặc đích | Mục đích |
| --- | --- | --- | --- | --- |
| Inbound | — | — | — | Thiết kế không thêm rule inbound để khởi tạo kết nối |
| Outbound | TCP | `80` | Đích `10.20.1.20/32` | Gửi yêu cầu HTTP đến EC2 web |
| Outbound | TCP | `443` | Đích `0.0.0.0/0` | Cho phép HTTPS khi thiết lập máy |

### 2.2. WebSG – EC2 web

**Dùng cho** EC2 web tại IP riêng dự kiến `10.20.1.20`.

| Chiều | Giao thức | Cổng | Nguồn hoặc đích | Mục đích |
| --- | --- | --- | --- | --- |
| Inbound | TCP | `80` | Nguồn `ClientSG` | Nhận yêu cầu HTTP từ máy kiểm thử |
| Outbound | TCP | `443` | Đích `0.0.0.0/0` | Cho phép HTTPS khi thiết lập máy |

**Điểm cần xác nhận.** Ảnh lúc tạo `WebSG` có dòng `All traffic → 0.0.0.0/0` ở outbound. Ảnh sau khi lưu sẽ xác nhận dòng này còn hay đã được thay bằng rule HTTPS theo thiết kế.

### 2.3. NlbSG – Network Load Balancer nội bộ

**Dùng cho** NLB nhận bản sao lưu lượng từ ENI của EC2 web.

| Chiều | Giao thức | Cổng | Nguồn hoặc đích | Mục đích |
| --- | --- | --- | --- | --- |
| Inbound | UDP | `4789` | Nguồn `10.20.1.20/32` | Nhận gói mirror VXLAN từ EC2 web |
| Outbound | UDP | `4789` | Đích `10.20.2.20/32` | Chuyển gói mirror đến EC2 cảm biến |
| Outbound | TCP | `8081` | Đích `10.20.2.20/32` | Gọi HTTP `/health` trên EC2 cảm biến |

### 2.4. SensorSG – EC2 cảm biến Suricata

**Dùng cho** EC2 cảm biến tại IP riêng dự kiến `10.20.2.20`.

| Chiều | Giao thức | Cổng | Nguồn hoặc đích | Mục đích |
| --- | --- | --- | --- | --- |
| Inbound | UDP | `4789` | Nguồn `NlbSG` | Nhận bản sao lưu lượng từ NLB |
| Inbound | TCP | `8081` | Nguồn `NlbSG` | Nhận health check từ NLB |
| Outbound | TCP | `443` | Đích `0.0.0.0/0` | Cho phép gửi log và tệp qua HTTPS khi có đường kết nối |

### 2.5. Cách lưu minh chứng cho từng nhóm

1. Vào **VPC → Security Groups**, lọc theo `suricata-vpc` và mở đúng nhóm cần kiểm tra.
2. Mở lần lượt **Inbound rules**, **Outbound rules** và **Tags**. Đối chiếu chiều, giao thức, cổng và nguồn hoặc đích với bảng của nhóm đó.

## 3. IAM

| Hạng mục | Kết quả hoặc kế hoạch |
| --- | --- |
| IAM role | Trang IAM hiển thị role `LabRole` có sẵn của Learner Lab. |
| Instance profile | Mục **Instance profile ARN** của `LabRole` hiển thị tên `LabInstanceProfile`. |
| EC2 dùng profile | Dự kiến gắn `LabInstanceProfile` cho EC2 cảm biến khi tạo máy. |
| Kiểm tra quyền từ EC2 | Sau khi triển khai, thử ghi sự kiện vào log group và tải một tệp lên bucket bằng quyền của EC2 cảm biến. |

## 4. Amazon S3

| Thuộc tính | Giá trị hoặc trạng thái | Vị trí kiểm tra |
| --- | --- | --- |
| Bucket | `suricata-evidence-24110349` | **S3 → Buckets** |
| Region | `us-east-1` | **Properties → Bucket overview** |
| Bucket Versioning | `Enabled` theo ảnh **Properties** | **Properties → Bucket Versioning** |
| Block Public Access | Bật theo thiết kế. Chưa có ảnh tab quyền để xác nhận. | **Permissions → Block public access** |
| Mã hóa mặc định | Dùng SSE-S3 theo thiết kế. Chưa có ảnh mục mã hóa để xác nhận. | **Properties → Default encryption** |
| Tệp kiểm tra | `week1-test.txt`, đã tải lên rồi tải xuống bằng phiên Learner Lab. Nội dung đối chiếu trùng bản gốc. | **Objects** và ảnh tải xuống |

## 5. CloudWatch Logs

| Thuộc tính | Giá trị ghi nhận |
| --- | --- |
| Log group | `/aws/lab/suricata-ids/alerts` |
| Region | `us-east-1` |
| Log class | `Standard` |
| Retention trên console | 2 tháng |
| Retention trong template mẫu | 7 ngày. Khi báo cáo kết quả đã tạo trên console, dùng giá trị 2 tháng. |
| Log cảnh báo từ cảm biến | Kiểm tra sau khi triển khai Suricata và CloudWatch Agent. |


## 6. Tag tài nguyên

| Tag key | Giá trị | Cách đối chiếu |
| --- | --- | --- |
| `Project` | `SuricataIDS` | Mở **Tags** của tài nguyên đồ án có hỗ trợ tag. |
| `Owner` | `24110349` | Kiểm tra trên VPC, subnet, route table, IGW, Security Groups, bucket và log group. |


## 7. Thông số dự kiến mang sang Week 2

### 7.1. EC2

| Vai trò | Subnet | IP riêng dự kiến | Nhóm bảo mật | Cấu hình cần chốt khi triển khai |
| --- | --- | --- | --- | --- |
| EC2 kiểm thử | Ứng dụng | `10.20.1.10` | `ClientSG` | Chọn AMI, loại máy được lab cho phép và cách truy cập. Dùng IP riêng để gọi web. |
| EC2 web | Ứng dụng | `10.20.1.20` | `WebSG` | Dự kiến `m5.large`. Kiểm tra loại máy trong Learner Lab và xác định ENI dùng làm nguồn mirror. |
| EC2 cảm biến | Giám sát | `10.20.2.20` | `SensorSG` | Chọn AMI và loại máy, gắn `LabInstanceProfile`, xác định đường HTTPS và chuẩn bị endpoint `/health`. |

### 7.2. NLB và Traffic Mirroring

| Thành phần | Trường cần cấu hình | Giá trị theo thiết kế |
| --- | --- | --- |
| NLB | Scheme, subnet, SG và listener | `internal`, subnet giám sát, `NlbSG`, UDP `4789` |
| Target group | Giao thức, cổng và đích | UDP `4789`, EC2 cảm biến tại `10.20.2.20` |
| Health check | Giao thức, port và path | HTTP trên TCP `8081`, `/health` |
| Traffic Mirror Session | Source, target và filter | ENI web, NLB nội bộ. Lọc chiều vào TCP đích `80` từ client và chiều ra TCP nguồn `80` về client. |
| Kết nối từ cảm biến | Đường HTTPS đến CloudWatch Logs và S3 | Cần chốt trong Learner Lab khi triển khai. |


| Mục nộp checkpoint | Tệp hoặc vị trí |
| --- | --- |
| Sơ đồ kiến trúc v1 và lý do chọn thiết kế | [Báo cáo Week 1](./report.md) |
| Danh sách dịch vụ và lý do chọn | [Tìm hiểu dịch vụ AWS](./services.md) |
| Repo Git, tài nguyên nền và kế hoạch tag | README của repo, tài liệu này và [ảnh minh chứng](../../evidence/week-01/foundation/) |
| Worklog Week 1 | Mục worklog trong báo cáo. Điền giờ thực tế, minh chứng và vấn đề đã xử lý. |
