# Week 1 – Tìm hiểu các dịch vụ AWS

Đồ án dùng Suricata để phân tích bản sao lưu lượng từ EC2 web, phát cảnh báo theo luật ET Open và lưu kết quả trên AWS. Bảng đầu là danh sách dịch vụ kèm lý do lựa chọn cho checkpoint Week 1. Chi tiết kiến trúc nằm trong [báo cáo Week 1](./report.md). Điều kiện triển khai, thông số và minh chứng nằm trong [cấu hình nền](./foundation.md).

## Dịch vụ được chọn cho đồ án

| Dịch vụ | Lý do chọn trong đồ án | Mốc thực hiện |
| --- | --- | --- |
| **Amazon VPC** | Tách subnet ứng dụng và subnet giám sát, đồng thời giữ luồng HTTP kiểm thử trên địa chỉ IP riêng. | Dựng mạng nền ở Week 1. |
| **AWS IAM** | Gắn quyền truy cập AWS cho EC2 cảm biến qua `LabRole` và `LabInstanceProfile` do Learner Lab cấp sẵn. | Week 1 xác nhận role và profile. Kiểm tra quyền từ EC2 sau khi tạo máy. |
| **Amazon EC2** | Chạy ba vai trò gồm máy kiểm thử, web và cảm biến. EC2 web có ENI làm nguồn mirror và dùng loại máy Nitro có hỗ trợ tính năng này. | Week 1 chốt thiết kế. Tạo và kiểm tra các máy ở Week 2. |
| **VPC Traffic Mirroring** | Cung cấp bản sao lưu lượng hai chiều để Suricata quan sát trong khi client vẫn gọi trực tiếp máy web. | Week 2 chọn ENI nguồn và cấu hình filter, target, session. |
| **Elastic Load Balancing (NLB)** | NLB nội bộ làm đích mirror vì có listener UDP để chuyển bản sao đến cảm biến. | Week 2 cấu hình listener, target group và health check. |
| **Amazon CloudWatch Logs** | Tra cứu cảnh báo theo thời điểm và đối chiếu sự kiện do cảm biến gửi lên. | Week 1 có log group nền. Thử gửi cảnh báo khi tích hợp cảm biến. |
| **Amazon S3** | Lưu tệp minh chứng và các tệp cảnh báo để tải về, phục vụ đối chiếu kết quả. | Week 1 tạo bucket và thử tải tệp. |
| **AWS CloudFormation** | Lưu cách cấu hình tài nguyên để có thể dựng lại lab và đối chiếu thay đổi. | Dùng cho phần tự động hóa. Trạng thái triển khai thực tế ghi theo console hoặc stack đã chạy. |

## 1. Amazon VPC và VPC Traffic Mirroring

| Thành phần | Khái niệm | Ví dụ dễ hiểu |
| --- | --- | --- |
| **VPC, Region và AZ** | VPC là mạng ảo được tạo trong một Region. Một VPC có thể chứa subnet ở nhiều Availability Zone (AZ). Mỗi subnet nằm trong một AZ. | Khi xác định vị trí của một máy EC2, xem Region của VPC và AZ của subnet chứa máy. |
| **Subnet và CIDR** | Subnet là một phần dải IP của VPC. CIDR biểu diễn dải địa chỉ và độ dài tiền tố mạng. | Hai subnet có thể dùng hai dải IP khác nhau trong cùng VPC. |
| **Route table và Internet Gateway** | Route table quyết định gói tin đi về đâu dựa trên địa chỉ đích. Internet Gateway cung cấp đường kết nối giữa VPC và Internet khi địa chỉ và định tuyến của tài nguyên phù hợp. | Route nội bộ chuyển gói trong VPC. Một route tới Internet Gateway xử lý lưu lượng có đích bên ngoài theo cấu hình mạng. |
| **Security Group và Network ACL** | Security Group kiểm soát lưu lượng tại tài nguyên và theo dõi trạng thái kết nối. Network ACL kiểm soát lưu lượng ở ranh giới subnet và xét hai chiều riêng. | Với một kết nối được Security Group cho phép, gói phản hồi được theo dõi như một phần của kết nối đó. |
| **ENI** | Elastic Network Interface là giao diện mạng ảo. Nó mang địa chỉ IP và liên kết với Security Group. | VPC Traffic Mirroring dùng ENI làm điểm lấy bản sao lưu lượng. |

### Traffic Mirroring hoạt động như thế nào

| Thành phần | Chức năng |
| --- | --- |
| **Source** | ENI nơi AWS lấy bản sao các gói đi vào hoặc đi ra. |
| **Filter** | Bộ điều kiện chọn gói theo chiều, giao thức, địa chỉ hoặc cổng. Chiều vào và ra được xét từ ENI nguồn. |
| **Target** | Tài nguyên nhận gói đã sao chép. Đồ án chọn NLB nội bộ làm đích nhận. |
| **Session** | Liên kết source, filter và target để AWS gửi các gói đã chọn. |
| **VXLAN** | Lớp đóng gói được thêm quanh bản sao. Cảm biến giải mã lớp này để đọc địa chỉ, giao thức và nội dung của gói bên trong. |

Tài liệu [VPC và Security Group](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-groups.html) và [cách Traffic Mirroring hoạt động](https://docs.aws.amazon.com/vpc/latest/mirroring/traffic-mirroring-how-it-works.html).

## 2. Amazon EC2 và AWS IAM

| Thành phần | Khái niệm | Điều cần hiểu khi làm lab |
| --- | --- | --- |
| **EC2 instance** | Máy chủ ảo để chạy hệ điều hành và ứng dụng. | Khi tạo máy, cần chọn AMI, loại máy, subnet, lưu trữ và quyền truy cập. |
| **AMI và instance type** | AMI cung cấp ảnh hệ điều hành và phần mềm ban đầu. Instance type quy định cấu hình phần cứng ảo như CPU và RAM. | Với máy làm nguồn mirror, kiểm tra chính xác loại máy có hỗ trợ Traffic Mirroring và có được Learner Lab cho phép hay không. |
| **IAM role và policy** | Role là danh tính có thể được đảm nhận. Policy quy định những hành động được phép thực hiện trên tài nguyên. | Một ứng dụng trên EC2 có thể dùng quyền của role để gọi dịch vụ AWS khác. |
| **Instance profile** | Cơ chế đưa IAM role vào EC2. | Khi EC2 cần gửi log hoặc tải tệp, quyền phải được kiểm tra từ chính máy sẽ chạy ứng dụng. |

Tài liệu [các loại máy EC2 hỗ trợ Traffic Mirroring](https://docs.aws.amazon.com/vpc/latest/mirroring/) và [IAM instance profile](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_use_switch-role-ec2_instance-profiles.html).

## 3. Elastic Load Balancing và CloudWatch

| Thành phần | Khái niệm | Ví dụ dễ hiểu |
| --- | --- | --- |
| **Network Load Balancer (NLB)** | Bộ cân bằng tải xử lý kết nối ở tầng vận chuyển, phù hợp với lưu lượng TCP hoặc UDP. | Một listener UDP có thể nhận gói mirror rồi chuyển đến cảm biến đăng ký trong target group. |
| **Listener, target group và health check** | Listener nhận lưu lượng trên giao thức và cổng đã cấu hình. Target group chứa đích nhận lưu lượng. Health check thăm dò tình trạng của đích. | Một target có thể trả lời HTTP health check trong khi nhóm vẫn đang kiểm tra chức năng xử lý gói UDP riêng. |
| **CloudWatch metrics và alarms** | Metric là số đo theo thời gian. Alarm đánh giá metric theo điều kiện đã đặt và có thể kích hoạt hành động. | Số target đang hoạt động là một metric. Có thể đặt alarm khi số đó giảm dưới ngưỡng. |
| **CloudWatch Logs và CloudWatch Agent** | CloudWatch Logs lưu bản ghi theo log group và log stream. Agent có thể thu thập bản ghi từ tệp trên máy. | Một sự kiện cảnh báo có thể được gửi từ tệp do Suricata ghi, rồi tìm lại theo thời điểm trong CloudWatch Logs. |

Tài liệu [NLB health checks](https://docs.aws.amazon.com/elasticloadbalancing/latest/network/target-group-health-checks.html), [CloudWatch Logs](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/WhatIsCloudWatchLogs.html) và [CloudWatch Agent](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Agent-Configuration-File-Details.html).

## 4. Amazon S3 và AWS CloudFormation

| Thành phần | Khái niệm | Ví dụ dễ hiểu |
| --- | --- | --- |
| **Bucket, object và object key** | S3 lưu trữ dữ liệu dạng đối tượng. Bucket chứa các object. Object key là tên dùng để xác định object trong bucket. | Một tệp cảnh báo nén hoặc tệp minh chứng có thể được lưu và tải về theo object key. |
| **Block Public Access, mã hóa và Versioning** | Block Public Access ngăn các hình thức cấp quyền công khai theo cấu hình. Mã hóa bảo vệ dữ liệu lưu trữ. Versioning giữ các phiên bản của object. | Khi kiểm tra bucket, xem quyền truy cập, cơ chế mã hóa và lịch sử phiên bản ở các mục riêng. |
| **CloudFormation template và stack** | Template là file khai báo tài nguyên và thuộc tính. Stack là nhóm tài nguyên CloudFormation quản lý từ template. | Có thể dùng cùng một template để dựng lại phần mạng cho một lượt thực hành khác. |
| **Resource tag** | Nhãn gồm một khóa và một giá trị gắn với tài nguyên. | Có thể lọc các tài nguyên cùng đồ án hoặc tra cứu người phụ trách theo tag. |

Tài liệu [Amazon S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html), [CloudFormation](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/Welcome.html) và [AWS resource tags](https://docs.aws.amazon.com/tag-editor/latest/userguide/tagging.html).

## 5. Suricata và ET Open

Suricata là phần mềm IDS chạy trên EC2 cảm biến. ET Open là bộ luật dùng để nhận diện mẫu lưu lượng. AF_PACKET là cơ chế bắt gói trên Linux. Sau khi giải mã VXLAN, Suricata đối chiếu lưu lượng bên trong với các chữ ký trong ET Open. Suricata ghi sự kiện vào `eve.json`. Một cảnh báo có thể được tìm theo `event_type`, thời điểm, mã luồng và mã chữ ký.

Tài liệu [Suricata Quickstart](https://docs.suricata.io/en/suricata-8.0.4/quickstart.html) và [EVE JSON](https://docs.suricata.io/en/suricata-8.0.4/output/eve/eve-json-output.html).

## Liên hệ với tài liệu học phần

| Tài liệu đã tham khảo | Nội dung sử dụng |
| --- | --- |
| **Báo cáo Week 1, Module 1–2** | Nhóm dịch vụ nền của AWS, khái niệm tài nguyên theo nhu cầu và giới thiệu CloudFormation. |
| **Tổng kết Module 3–5, Week 2** | Region/AZ, danh tính và quyền IAM, VPC, ENI, route table và Security Group. |
| **Tổng kết Module 6–8, Week 3** | Các lựa chọn khi tạo EC2, instance profile và lưu trữ đối tượng bằng S3. |
| **Tổng kết Module 9–10, Week 4** | Góc nhìn bảo mật, độ tin cậy và chi phí trong thiết kế. Cơ chế listener, target group, health check và giám sát bằng CloudWatch. |

Nội dung VPC Traffic Mirroring, CloudWatch Agent và Suricata được đối chiếu thêm với các trang tài liệu liên kết trong từng mục.
