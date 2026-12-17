# Báo cáo Tuần 2 – Triển khai và kiểm thử Suricata IDS

**Đề tài:** A Suricata Intrusion Detection System with VPC Traffic Mirroring  
**Môn học:** Cloud Computing đợt 2 – HK1 2026–2027  
**GVHD:** Huỳnh Xuân Phụng  
**Sinh viên:** Nguyễn Trọng Thức – 24110349  
**Vai trò:** Trưởng nhóm  
**Ngày kiểm thử:** 17/12/2026  
**GitHub:** [Suricata IDS với VPC Traffic Mirroring](https://github.com/Yhucyor/suricata-ids-traffic-mirroring)

**Trạng thái:** Đã hoàn thành triển khai và kiểm thử chức năng chính; cần xác nhận giờ thực tế, kết thúc phiên lab và cập nhật trạng thái cuối cùng.

## 1. Mục tiêu Tuần 2

- Triển khai 3 EC2 gồm máy kiểm thử, Web Server và Suricata Sensor trên hạ tầng đã xây dựng ở Tuần 1.
- Kiểm tra khả năng truy cập HTTP qua IP riêng trong VPC.
- Cài đặt Suricata, cập nhật bộ luật ET Open và cấu hình nhận gói VXLAN.
- Triển khai NLB nội bộ và VPC Traffic Mirroring để chuyển bản sao lưu lượng HTTP đến Sensor.
- Kiểm tra khả năng ghi nhận lưu lượng bình thường và phát hiện nội dung khớp signature bằng kịch bản mô phỏng nội bộ.
- Lưu cấu hình, mã nguồn, log và ảnh minh chứng để phục vụ Tuần 3.

## 2. Kế hoạch thực hiện

| Hạng mục | Công việc dự kiến | Kết quả cần kiểm tra | Giờ dự kiến |
|---|---|---|---:|
| 1. Rà soát hạ tầng | Kiểm tra subnet, định tuyến, Security Group và loại EC2 hỗ trợ Traffic Mirroring. | Chốt IP riêng, subnet và Security Group. | 1,0 |
| 2. Tạo EC2 và thử HTTP | Triển khai Client, Web Server, Sensor; cài Nginx và thử kết nối. | Client nhận HTTP 200 qua IP riêng của Web. | 1,5 |
| 3. Cài đặt Suricata | Cài Suricata, ET Open, cấu hình AF_PACKET, VXLAN và endpoint health check. | Suricata chạy, nạp luật và health check phản hồi. | 1,5 |
| 4. Cấu hình NLB và Traffic Mirroring | Tạo NLB nội bộ, target group, mirror target, filter và session. | NLB có target healthy; session sao chép HTTP hai chiều. | 2,0 |
| 5. Kiểm tra mirror và cảnh báo | Bắt gói VXLAN, kiểm thử HTTP bình thường và nội dung mô phỏng. | Sensor nhận gói, ghi HTTP event và alert. | 1,5 |
| 6. Tổng hợp và kết thúc phiên lab | Lưu mã nguồn, cấu hình, log, ảnh, worklog; dừng hoặc xóa tài nguyên. | Có minh chứng, báo cáo và ghi nhận cleanup. | 0,5 |
| | **Tổng thời lượng dự kiến** | | **8,0** |

## 3. Công việc đã thực hiện

### 3.1. Rà soát hạ tầng AWS

Kiểm tra lại hạ tầng Tuần 1, các subnet, Route Table, Internet Gateway, Security Group và LabInstanceProfile. Cấu hình được sử dụng ở Region `us-east-1`, AZ `us-east-1a`.

| Thành phần | Thông tin |
|---|---|
| VPC | suricata-vpc – 10.20.0.0/16 |
| Application subnet | suricata-app-subnet – 10.20.1.0/24 |
| Monitoring subnet | suricata-monitor-subnet – 10.20.2.0/24 |
| Tags | Project=SuricataIDS, Owner=24110349 |
| Instance profile | LabInstanceProfile |

Web EC2 sử dụng m5.large thuộc dòng Nitro và hỗ trợ Traffic Mirroring, đã được kiểm chứng bằng việc tạo session và nhận gói tại Sensor.

**Minh chứng:** [Rà soát hạ tầng](../../evidence/week-02/infrastructure-review/)

### 3.2. Triển khai EC2 và kiểm tra HTTP

| EC2 | Instance type | Hệ điều hành | Private IP | EBS gp3 |
|---|---|---|---|---:|
| suricata-client | t3.micro | Amazon Linux 2023 | 10.20.1.10 | 8 GiB |
| suricata-web | m5.large | Amazon Linux 2023 | 10.20.1.20 | 15 GiB |
| suricata-sensor | t3.large | Ubuntu 24.04.5 LTS | 10.20.2.20 | 24 GiB |
| **Tổng cộng** | **3 EC2, 6 vCPU** | | | **47 GiB** |

- Kết nối đủ 3 EC2 bằng Session Manager.
- Cài đặt Nginx 1.30.8 trên Web Server, bật tự khởi động và tạo trang web minh họa.
- Kiểm tra từ Client đến Web qua TCP 80 bằng IP riêng.
- Kết quả thực tế: HTTP 200 OK; IP nguồn 10.20.1.10 và IP đích 10.20.1.20. Một lần đo ghi nhận thời gian phản hồi 0,000700 giây. Đây là số đo đơn lẻ, không phải kết quả benchmark.

Tổng tài nguyên EC2 và EBS đã triển khai nằm trong giới hạn số instance, vCPU và dung lượng của Learner Lab. Các instance sử dụng public IPv4 để kết nối dịch vụ quản trị/tải gói trong lab nhưng HTTP kiểm thử đi qua IP riêng.

**Minh chứng:** [EC2 và HTTP](../../evidence/week-02/ec2-http-test/)

### 3.3. Cài đặt Suricata và Health Check

Cài Suricata trên Ubuntu 24.04 LTS, cập nhật bộ luật ET Open bằng suricata-update. Kiểm tra cấu hình và khởi động dịch vụ.

| Thông số | Kết quả |
|---|---|
| Suricata | 8.0.9 RELEASE |
| suricata-update | 1.3.8 |
| Capture mode | AF_PACKET_DEV |
| Interface | ens5 |
| HOME_NET | 10.20.1.20/32 (Web Server cần giám sát) |
| EXTERNAL_NET | !$HOME_NET |
| BPF filter | udp dst port 4789 |
| VXLAN | Enabled, UDP 4789 |
| Rules loaded | 53.766 |
| Rules failed / skipped | 0 / 0 |
| Log | eve.json, fast.log, stats.log |

Xây dựng dịch vụ Python Health Check lắng nghe TCP 8081, đường dẫn `/health`, để NLB kiểm tra trạng thái Suricata. Kiểm thử đạt HTTP 200 khi dịch vụ chạy, HTTP 503 khi dừng và HTTP 200 sau khi khởi động lại. Health Check chỉ kiểm tra trạng thái dịch vụ, không xác nhận toàn bộ khả năng phân tích lưu lượng.

**Mã nguồn:** [Sensor](../../sensor/)  
**Minh chứng:** [Cài đặt Suricata](../../evidence/week-02/suricata-setup/)

### 3.4. Cấu hình NLB và VPC Traffic Mirroring

| Thành phần | Cấu hình thực tế |
|---|---|
| NLB | suricata-nlb, Internal, IPv4 |
| Subnet | suricata-monitor-subnet, us-east-1a |
| Listener | UDP 4789 |
| Target group | suricata-udp-tg, UDP 4789 |
| Registered target | suricata-sensor – Healthy |
| Health check | HTTP, TCP 8081, /health, mã 200 |
| Mirror target | suricata-mirror-target, loại Network Load Balancer |
| Mirror filter | suricata-http-filter |
| Mirror session | suricata-http-session |
| Mirror source | ENI của suricata-web |
| Session number | 1 |
| VNI | 6617414 |
| Packet length | 8500 byte |

Mirror filter chỉ sao chép lưu lượng TCP giữa Client và Web Server theo hai chiều:

| Chiều trên ENI Web | IP nguồn | Cổng nguồn | IP đích | Cổng đích |
|---|---|---|---|---|
| Ingress | 10.20.1.10/32 | Any | 10.20.1.20/32 | 80 |
| Egress | 10.20.1.20/32 | 80 | 10.20.1.10/32 | Any |

Gói tin được đóng gói VXLAN, gửi qua NLB đến Sensor. Lưu lượng HTTP gốc vẫn tiếp tục giữa Client và Web; Sensor hoạt động ở chế độ IDS thụ động.

**Minh chứng:** [NLB và Traffic Mirroring](../../evidence/week-02/traffic-mirroring/)

### 3.5. Kiểm thử Traffic Mirroring và phát hiện cảnh báo

**Kiểm thử lưu lượng bình thường**

Client gửi 3 HTTP request và nhận đủ 3 phản hồi HTTP 200. Kết quả tcpdump tại Sensor ghi nhận 12 gói trong lần bắt có giới hạn, 30 gói qua bộ lọc, 0 gói bị kernel loại bỏ. Thống kê Suricata sau lần kiểm thử ghi nhận 30 gói VXLAN, 30 gói TCP và 5.685 byte.

Suricata ghi nhận HTTP event của cả 3 request với `pkt_src: vxlan encapsulation`.

**Negative Test và Positive Test**

| Bài kiểm thử | Dữ liệu | Kết quả thực tế |
|---|---|---|
| Negative Test | /normal.txt – service healthy | HTTP 200; có HTTP event, chưa ghi nhận SID 2100498 tại thời điểm kiểm tra ban đầu. |
| Positive Test | /positive.txt – uid=0(root) | HTTP 200; sinh cảnh báo SID 2100498. |

Bài kiểm thử chỉ sử dụng chuỗi văn bản mô phỏng trên Web Server thuộc lab, không khai thác lỗ hổng hay thực hiện tấn công thật.

**Đối chiếu cảnh báo**

| Trường | Giá trị |
|---|---|
| Signature ID / revision | 2100498 / 7 |
| Signature | GPL ATTACK_RESPONSE id check returned root |
| Category | Potentially Bad Traffic |
| Alert severity | 2 |
| Action | allowed |
| Source | 10.20.1.20:80 |
| Destination | 10.20.1.10:53826 |
| App protocol | HTTP |
| Packet source | vxlan encapsulation |
| Flow ID | 1261281329567389 |

HTTP event và Alert event có cùng Flow ID, xác nhận cảnh báo thuộc phiên HTTP kiểm thử. Trong log có 4 cảnh báo khớp SID 2100498:

| Thời điểm sinh cảnh báo (UTC, 17/12/2026) | Packet source | Nhận xét |
|---|---|---|
| 16:09:27.034479 | vxlan encapsulation | Cảnh báo trong lần kiểm thử có khoảng nghỉ TCP. |
| 16:12:59.908436 | stream (flow timeout) | Cảnh báo trễ. |
| 16:14:36.496501 | stream (flow timeout) | Cảnh báo trễ. |
| 16:16:07.178596 | stream (flow timeout) | Cảnh báo trễ. |

Ba cảnh báo flow timeout xuất hiện khoảng 10 phút sau khi phiên bắt đầu. Lần kiểm thử có khoảng nghỉ ghi nhận alert khoảng 3 giây sau khi phiên bắt đầu; trong đó kịch bản chủ động chờ 1 giây sau kết nối và 2 giây trước khi đóng kết nối. Các số liệu này được lấy từ một số phiên kiểm thử, không phải đánh giá hiệu năng trên tải lớn.

**Mã nguồn:** [Kịch bản kiểm thử](../../tests/)  
**Minh chứng:** [Ảnh và log kiểm thử](../../evidence/week-02/mirroring-alert-test/)  
**Log:** [EVE alerts](../../evidence/week-02/mirroring-alert-test/logs/eve-alert.jsonl) · [Fast alerts](../../evidence/week-02/mirroring-alert-test/logs/fast-alert.log) · [Flow correlation](../../evidence/week-02/mirroring-alert-test/logs/flow-correlation.jsonl)

### 3.6. Tổng hợp minh chứng và kết thúc phiên lab

- Lưu mã nguồn Health Check, systemd service, cấu hình tham chiếu Suricata và cấu hình khắc phục Unix socket.
- Lưu kịch bản kiểm thử, dữ liệu mẫu và mã nguồn trang web.
- Lưu các log thực tế và ảnh minh chứng theo từng hạng mục.
- Bổ sung hướng dẫn sử dụng Sensor và kiểm thử vào repository.

- [x] Tổng hợp mã nguồn, cấu hình, log và ảnh minh chứng.
- [ ] Xác nhận commit/push bản báo cáo cuối cùng lên GitHub.
- [ ] Điền giờ làm việc thực tế vào worklog.
- [ ] Dừng hoặc xóa tài nguyên theo quy định Learner Lab; ghi nhận trạng thái sau cleanup.

## 4. Kết quả đạt được

| Hạng mục | Trạng thái |
|---|---|
| Rà soát hạ tầng | Hoàn thành |
| Triển khai EC2 và HTTP | Hoàn thành |
| Cài đặt Suricata và ET Open | Hoàn thành |
| NLB và VPC Traffic Mirroring | Hoàn thành |
| Kiểm thử nhận gói VXLAN | Thành công |
| Positive Test – SID 2100498 | Thành công |
| Ghi log eve.json và fast.log | Thành công |
| Tổng hợp báo cáo và kết thúc phiên lab | Chờ hoàn tất |

Hệ thống đã đạt mục tiêu kỹ thuật chính của Tuần 2: nhận bản sao lưu lượng từ Web Server, phân tích HTTP và sinh cảnh báo khi nội dung khớp signature.

## 5. Khó khăn và cách xử lý

| Vấn đề | Cách xử lý | Kết quả |
|---|---|---|
| AMI Ubuntu 22.04 có SQL Server không phù hợp instance type | Chọn Ubuntu 24.04 LTS không kèm SQL Server. | Khởi tạo Sensor thành công. |
| Kho APT sử dụng HTTP trong khi Sensor chỉ cho outbound HTTPS | Chuyển địa chỉ kho APT sang HTTPS. | Cập nhật và cài gói được. |
| Quá trình cài gói Suricata chưa hoàn tất | Chạy dpkg --configure -a và apt-get check; xác nhận suricata-update đã được tích hợp trong gói Suricata. | Suricata 8.0.9 hoạt động. |
| Mirror filter outbound chọn nhầm cổng đích 80 | Đổi cổng nguồn thành 80. | Sao chép được cả HTTP request và response. |
| Một số phiên HTTP không sinh alert ngay | Đọc PCAP, phát hiện FIN xuất hiện trước SYN tại Sensor; kiểm thử lại bằng Python với khoảng nghỉ giữa các giai đoạn kết nối. | Ghi nhận alert đúng SID; các lần trước cũng xuất hiện alert khi flow timeout. |
| Suricatasc không kết nối được sau khi EC2 khởi động lại | Tạo systemd drop-in runtime-directory.conf để tạo thư mục /run/suricata với đúng quyền trước khi khởi động Suricata. | Socket được tạo; truy vấn 53.766 luật thành công sau restart. |

**Ghi chú:** Khoảng nghỉ TCP chỉ là biện pháp kiểm thử trong lab, chưa khắc phục triệt để hiện tượng gói đến sai thứ tự. Bản sửa Unix socket đã được xác nhận sau restart dịch vụ; chưa kiểm thử bằng một lần reboot EC2 độc lập sau bản sửa.

## 6. Worklog Tuần 2

**Sinh viên:** Nguyễn Trọng Thức – 24110349  
**Vai trò:** Trưởng nhóm

| Hạng mục | Công việc thực hiện | Giờ kế hoạch | Giờ thực tế |
|---|---|---:|---|
| 1 | Kiểm tra VPC, subnet, định tuyến, Security Group và loại EC2. | 1,0 | 1.5 |
| 2 | Tạo 3 EC2, cài Nginx và kiểm thử HTTP. | 1,5 | 1.5 |
| 3 | Cài Suricata, cập nhật ruleset, cấu hình AF_PACKET, VXLAN và Health Check. | 1,5 | 1.5 |
| 4 | Triển khai NLB, target group, mirror target, filter và session. | 2,0 | 2.5 |
| 5 | Bắt gói, kiểm thử HTTP và cảnh báo; phân tích hiện tượng packet reordering. | 1,5 | 1.5 |
| 6 | Lưu minh chứng, sửa runtime socket, cập nhật tài liệu, GitHub và cleanup. | 0,5 | 1 |
| | **Tổng cộng** | **8,0** | **9.5** |

Các cột giờ thực tế cần được điền theo thời gian thực sự làm việc, không mặc định bằng 8 giờ của kế hoạch. Chi phí cuối đợt sẽ được báo cáo theo thông tin AWS Learner Lab.

## 7. Minh chứng triển khai trên GitHub

Trong Tuần 2, các công việc được chia thành từng hạng mục và commit riêng lên GitHub. Việc này giúp theo dõi tiến độ triển khai, đối chiếu mã nguồn, cấu hình và minh chứng tương ứng với từng công việc.

**Repository:** [Suricata IDS với VPC Traffic Mirroring](https://github.com/Yhucyor/suricata-ids-traffic-mirroring)

| Hạng mục | Nội dung thực hiện | Ngày commit | Link commit |
| --- | --- | --- | --- |
| 1. Rà soát hạ tầng | Kiểm tra hạ tầng AWS, cấu hình mạng và tài nguyên dự kiến sử dụng. | 17/12/2026 | [f860983](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/f860983) |
| 2. Triển khai EC2 và HTTP | Khởi tạo 3 EC2, cài đặt Nginx và kiểm tra kết nối HTTP qua IP riêng. | 17/12/2026 | [8f8b433](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/8f8b433) |
| 3. Cài đặt Suricata | Cài đặt Suricata IDS, cập nhật ET Open, cấu hình VXLAN và dịch vụ Health Check. | 17/12/2026 | [fd407de](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/fd407de) |
| 4. NLB và Traffic Mirroring | Cấu hình NLB nội bộ, Target Group, Mirror Target, Mirror Filter và Mirror Session. | 17/12/2026 | [44877db](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/44877db) |
| 5. Kiểm thử hệ thống IDS | Kiểm tra riêng khả năng nhận bản sao VXLAN và khả năng phát hiện, ghi cảnh báo của Suricata. | 17/12/2026 | [1926ef1](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/1926ef1) |
| 6. Tổng hợp minh chứng | Lưu cấu hình Sensor, mã nguồn kiểm thử, trang web Nginx, log cảnh báo và cấu hình sửa lỗi Unix socket. | 17/12/2026 | [ca1770c](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/ca1770c) |

Các commit minh chứng những công việc đã thực hiện trên AWS Learner Lab, bao gồm cấu hình tài nguyên, mã nguồn, ảnh chụp màn hình và log kiểm thử thực tế.


## 8. Sử dụng công cụ AI

ChatGPT được sử dụng để tham khảo kiến thức về các dịch vụ AWS, lập kế hoạch, hỗ trợ viết câu lệnh AWS CLI và Python, cấu hình Suricata, phân tích log, xử lý sự cố và soạn tài liệu. Sinh viên trực tiếp thao tác, triển khai và kiểm thử trên AWS Learner Lab, đối chiếu kết quả bằng Console, CLI và log thực tế. Các cấu hình và mã nguồn có AI hỗ trợ cần được hiểu và giải thích khi vấn đáp.


## 9. Kết luận và công việc Tuần 3

Trong Tuần 2, đã triển khai và kiểm tra chức năng chính của hệ thống Suricata IDS trên AWS. Sensor nhận được lưu lượng HTTP hai chiều qua VPC Traffic Mirroring và NLB nội bộ, giải mã VXLAN và tạo cảnh báo SID 2100498 trong log. Hệ thống mới được kiểm thử với lưu lượng nhỏ và nội dung mô phỏng; chưa đánh giá hiệu năng với tải lớn hoặc độ tin cậy phát hiện trong nhiều tình huống.

Tuần 3 dự kiến:

- Tích hợp chuyển cảnh báo từ eve.json lên CloudWatch Logs.
- Thiết lập lưu trữ log cảnh báo trên Amazon S3.
- Kiểm tra quyền LabRole, bảo mật tài nguyên và chính sách lưu trữ.
- Xây dựng hoặc bổ sung CloudFormation để có thể triển khai lại hạ tầng.
- Kiểm tra luồng cảnh báo từ Sensor đến các dịch vụ lưu trữ và giám sát.

**Trạng thái cuối phiên lab:** [Điền sau khi cleanup và kiểm tra tài nguyên thực tế].
