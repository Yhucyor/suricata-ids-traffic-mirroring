
# Kiểm chứng khả năng tự khôi phục Suricata sau reboot EC2

- Sinh viên: Nguyễn Trọng Thức – 24110349
- Dự án: Suricata IDS với VPC Traffic Mirroring
- Ngày thực hiện: 23/12/2026
- Region: us-east-1

## 1. Mục tiêu

Trong tuần 2, Suricata gặp lỗi không thể tạo Unix Command Socket do thư mục /run/suricata chưa được tạo với quyền phù hợp sau khi hệ điều hành khởi động.

Lỗi đã được xử lý bằng cấu hình systemd drop-in. Tuy nhiên, bản sửa mới chỉ được kiểm chứng thông qua việc restart dịch vụ.

Theo nhận xét của GVHD, tuần 3 thực hiện reboot độc lập EC2 Sensor để xác nhận:

- Suricata tự động khởi động cùng hệ điều hành.
- Thư mục runtime và Unix Socket được tạo lại tự động.
- Bộ luật ET Open được nạp đầy đủ.
- Health Service tiếp tục hoạt động.
- Sensor tiếp tục nhận VXLAN, phân tích HTTP và phát hiện cảnh báo.

## 2. Cấu hình khắc phục từ tuần 2

File cấu hình:

`/etc/systemd/system/suricata.service.d/runtime-directory.conf`

~~~ini
[Service]
ExecStartPre=/usr/bin/install -d -o suricata -g suricata -m 0750 /run/suricata
~~~

Cấu hình ExecStartPre tạo thư mục /run/suricata với chủ sở hữu và quyền truy cập phù hợp trước khi Suricata khởi động.

Thư mục runtime được tạo lại tự động, không cần thao tác thủ công sau mỗi lần reboot.

File cấu hình được lưu trong repository tại:

`sensor/runtime-directory.conf`

## 3. Thông tin EC2 Sensor

| Thuộc tính | Giá trị |
| --- | --- |
| Instance Name | suricata-sensor |
| Instance ID | i-0818a0f51591b1f47 |
| Private IP | 10.20.2.20 |
| Network Interface | ens5 |
| Hệ điều hành | Ubuntu 24.04 LTS |
| Suricata Version | 8.0.9 |
| Capture Mode | AF_PACKET_DEV |
| Region | us-east-1 |

Chỉ thực hiện reboot EC2 Sensor, không reboot EC2 Web và EC2 Client.

## 4. Quy trình tự khôi phục

~~~mermaid
flowchart TD
    A[Reboot EC2 Sensor] --> B[Hệ điều hành khởi động]
    B --> C[Systemd khởi động các dịch vụ]
    C --> D[ExecStartPre tạo thư mục runtime]
    D --> E[Suricata khởi động]
    E --> F[Tạo Unix Command Socket]
    E --> G[Nạp bộ luật ET Open]
    F --> H[Kiểm tra bằng suricatasc]
    G --> I[Suricata Engine hoạt động]
    C --> J[Health Service khởi động]
    I --> K[Nhận và phân tích VXLAN]
    K --> L[Ghi HTTP Event và Alert]
~~~

## 5. Kết quả kiểm tra sau reboot

### 5.1. Thông tin khởi động

| Nội dung | Kết quả |
| --- | --- |
| Thời điểm hệ điều hành khởi động | 12:50 UTC |
| Thời điểm bắt đầu Suricata Service | 12:50:42 UTC |
| Suricata Service active | 12:50:43 UTC |
| Suricata Engine started | 12:51:12 UTC |
| Boot ID sau reboot | 11f4e4ba-2d0a-47e7-a03f-4276e08f0478 |

### 5.2. Kiểm tra dịch vụ và Unix Socket

| Tiêu chí | Kết quả |
| --- | --- |
| Suricata Service enabled | Có |
| Suricata Service active | Có |
| Health Service enabled | Có |
| Health Service active | Có |
| ExecStartPre | SUCCESS |
| Thư mục /run/suricata | Được tạo lại |
| Unix Command Socket | Tồn tại |
| Socket Owner | suricata:suricata |
| Capture Interface | ens5 |
| Capture Mode | AF_PACKET_DEV |
| Rules Loaded | 53766 |
| Rules Failed | 0 |
| Rules Skipped | 0 |
| Socket và Permission Error trong Journal | Không tìm thấy |
| Health Endpoint | HTTP 200 |

Suricata hoàn tất khởi động Engine sau khoảng 30 giây kể từ thời điểm systemd bắt đầu khởi động dịch vụ.

## 6. Kiểm thử Traffic Mirroring sau reboot

Hệ thống tiếp tục sử dụng kiến trúc Direct ENI đã triển khai trong hạng mục Packet Reordering.

~~~mermaid
flowchart LR
    C["EC2 Client<br/>10.20.1.10"]
    W["EC2 Web<br/>10.20.1.20"]
    S["Suricata Sensor<br/>10.20.2.20"]

    C -->|HTTP TCP 80| W
    W -->|Direct ENI - VXLAN UDP 4789| S
    S --> E["eve.json"]
    S --> F["fast.log"]
~~~

Tiến hành một Negative Test và ba Positive Test trong môi trường lab.

- Negative Test: normal.txt chứa nội dung service healthy.
- Positive Test: positive.txt chứa mẫu kiểm thử uid=0(root).

Các mẫu kiểm thử không thực hiện khai thác hệ thống thực tế mà chỉ dùng nội dung mô phỏng nhằm kiểm tra khả năng phát hiện signature.

### 6.1. Kết quả thu thập gói tin

| Tiêu chí | Kết quả |
| --- | ---: |
| HTTP request | 4 |
| HTTP thành công | 4 |
| Gói tin nhận bởi filter | 40 |
| Gói tin bị drop bởi kernel | 0 |
| Dung lượng PCAP | 6,7 KB |
| VXLAN Port | 4789 |
| VNI | 6617414 |
| HTTP Event ghi nhận | 4 |

### 6.2. Kiểm tra cảnh báo SID 2100498

| Test | Source Port | Flow ID | HTTP Status | Alert |
| --- | ---: | --- | ---: | ---: |
| Negative | 49136 | 1305128291303183 | 200 | 0 |
| Positive 01 | 34078 | 1731306229011935 | 200 | 1 |
| Positive 02 | 34090 | 1971161259664143 | 200 | 1 |
| Positive 03 | 34092 | 1992032098302243 | 200 | 1 |

Signature được kiểm tra:

- SID: 2100498.
- Revision: 7.
- Signature: GPL ATTACK_RESPONSE id check returned root.
- Packet Source: vxlan encapsulation.

Kết quả:

- Negative Test: không sinh cảnh báo SID 2100498.
- Positive Test: phát hiện thành công 3/3 request.
- Tổng số Alert SID 2100498: 3.
- Không quan sát thấy lỗi phát hiện trong bốn trường hợp kiểm thử này.

## 7. Minh chứng

Thư mục:

`evidence/week-03/sensor-reboot-validation/screenshots/`

| Nhóm ảnh | Nội dung |
| --- | --- |
| 01–03 | Trạng thái trước reboot và yêu cầu reboot |
| 04–06 | Trạng thái sau reboot, Service và Unix Socket |
| 07–08 | Journal Log, Ruleset và Health Service |
| 09–10 | HTTP Test và thu thập VXLAN |
| 11–12 | HTTP Event và đối chiếu Alert |

## 8. Đánh giá

Bản sửa systemd đã hoạt động thành công sau lần reboot EC2 Sensor độc lập.

Suricata tự khởi động, tự tạo lại Unix Socket, nạp đầy đủ 53766 luật và tiếp tục nhận bản sao lưu lượng VXLAN.

Kết quả kiểm thử xác nhận khả năng phân tích HTTP và phát hiện cảnh báo sau reboot mà không cần restart dịch vụ hoặc tạo thư mục runtime thủ công.

Trong thời gian khởi động lại, Sensor tạm thời không thực hiện giám sát lưu lượng. Khả năng duy trì giám sát liên tục trong trường hợp Sensor gặp sự cố chưa được triển khai.

## 9. Kết luận

Hoàn thành kiểm chứng bản sửa Unix Socket theo yêu cầu của GVHD.

Hệ thống Suricata IDS có khả năng tự khôi phục chức năng sau lần reboot EC2 độc lập được thực hiện trong môi trường AWS Learner Lab.

Kết quả là cơ sở để tiếp tục tích hợp cảnh báo với CloudWatch Logs và Amazon S3.
