# Ghi chú sự cố và xử lý trong Tuần 2

Tài liệu ghi lại các tình huống thực tế gặp khi triển khai, lý do kiểm tra và kết quả sau xử lý. Các vấn đề chưa kiểm chứng đầy đủ được giữ lại để theo dõi.

## 1. Tổng hợp sự cố

| Sự cố | Biểu hiện | Xử lý và trạng thái |
|---|---|---|
| Chọn AMI chưa phù hợp | Gặp trở ngại khi lựa chọn AMI SQL Server với loại máy dự kiến | Chuyển sang Ubuntu Server 24.04 LTS cho Sensor |
| Cập nhật APT | Kho Ubuntu sử dụng HTTP, trong khi SensorSG giới hạn outbound HTTPS | Đổi URI kho phù hợp sang HTTPS và cập nhật lại |
| Cấu hình gói chưa xong | suricata chưa được cấu hình hoàn chỉnh | Chạy dpkg --configure -a, apt-get check; xác nhận version |
| Mirror Filter chiều outbound | Nhầm Destination port 80 cho HTTP response | Chuyển thành Source port 80; xác nhận cả hai chiều |
| Target Group chưa gắn NLB | Target ở trạng thái Unused | Gắn listener UDP 4789 với target group; target chuyển Healthy |
| Thứ tự packet TCP | Có bản sao HTTP response nhưng chưa có HTTP event/alert ngay | Kiểm tra pcap, thử kết nối có khoảng nghỉ; phát hiện được mẫu, chưa giải quyết triệt để |
| Unix command socket sau khi khởi động lại EC2 | Suricata chạy nhưng suricatasc không kết nối | Thêm systemd drop-in tạo /run/suricata trước khi chạy dịch vụ |

## 2. APT và cài đặt Suricata

Sensor truy cập Internet bằng HTTPS. Kiểm tra kết nối HTTPS trước khi thay đổi nguồn phần mềm:

```bash
curl -I --connect-timeout 5 --max-time 15 https://archive.ubuntu.com/ubuntu/dists/noble/InRelease
curl -I --connect-timeout 5 --max-time 15 https://rules.emergingthreats.net/
```

Cả hai trả về HTTP 200 trong buổi lab. Sau khi sử dụng nguồn HTTPS phù hợp, hoàn tất quá trình cấu hình gói:

```bash
sudo dpkg --configure -a
sudo apt-get check
suricata -V
suricata-update --version
dpkg -S /usr/bin/suricata-update
```

Kết quả: Suricata 8.0.9 RELEASE và suricata-update 1.3.8. Trong gói cài hiện tại, lệnh suricata-update thuộc package suricata, nên không cần suy ra rằng updater bị thiếu chỉ vì package riêng không có trạng thái ii.

## 3. Sai chiều cổng trong Mirror Filter

Inbound và outbound của filter được xác định theo ENI nguồn là Web Server:

| Chiều | Source | Destination | Cổng đúng |
|---|---|---|---|
| Ingress | Client | Web | Destination port 80 |
| Egress | Web | Client | Source port 80 |

HTTP response xuất phát từ cổng dịch vụ 80 và quay lại cổng tạm thời của Client, không phải cổng đích 80. Sau khi sửa outbound, kiểm tra bằng AWS CLI với các trường IngressFilterRules và EgressFilterRules.

## 4. TCP packet reordering

### Hiện tượng

Ngày 17/12/2026, khi kiểm thử mẫu positive.txt, Client nhận HTTP 200 và nội dung uid=0(root), nhưng một số lượt đầu chưa có HTTP event và SID 2100498 ngay trong eve.json. fast.log ghi cảnh báo:

```text
[1:2210010:3] SURICATA STREAM 3way handshake wrong seq wrong ack
```

Trên Sensor đã bắt gói bằng tcpdump vào /tmp/positive-test.pcap. Một lần đọc pcap ghi nhận 8 gói, không có gói bị kernel báo drop trong lần bắt đó.

### Phân tích

TCP sử dụng sequence number và acknowledgement number để sắp xếp dữ liệu của một kết nối. Với bản sao lưu lượng, Sensor không nằm trên đường đi thật của HTTP. Nếu gói mirror đến khác thứ tự, việc theo dõi trạng thái TCP và tái lắp ghép nội dung có thể gặp khó khăn.

```mermaid
flowchart TB
    subgraph EXPECT["Thứ tự TCP thông thường (rút gọn)"]
        A["SYN"] --> B["SYN-ACK"] --> C["ACK"] --> D["HTTP request"] --> E["HTTP response"] --> F["FIN"]
    end
    subgraph OBS["Thứ tự quan sát trong PCAP 16:06:06"]
        P["FIN-ACK từ Client"] --> Q["ACK từ Web"] --> R["SYN"] --> S["SYN-ACK"] --> T["ACK"] --> U["HTTP GET"] --> V["ACK từ Web"] --> X["HTTP response kèm FIN"]
    end
```

PCAP cho thấy gói FIN từ Client đến trước gói SYN cùng kết nối 10.20.1.10:54656 → 10.20.1.20:80. Thứ tự quan sát trên Sensor không tương đương thứ tự thật ở Client/Web.

AWS ghi nhận khả năng bản sao đến không đúng thứ tự khi dùng NLB làm mirror target. Tuy nhiên, chỉ từ một PCAP chưa đủ khẳng định NLB là nguyên nhân duy nhất trong lab.

### Cách kiểm tra

- Xác nhận TCP handshake và dữ liệu HTTP trong PCAP bằng tcpdump.
- So sánh thời gian và flow_id của HTTP event với alert trong eve.json.
- Thử một kết nối mới có khoảng nghỉ 1 giây sau khi kết nối và 2 giây sau khi đọc response, trước khi đóng kết nối.
- Tiếp tục theo dõi log để phân biệt chưa phát hiện với phát hiện muộn.

### Kết quả

Lượt /positive.txt?lab-retest=2 ghi HTTP event lúc 16:09:25 UTC và alert SID 2100498 lúc 16:09:27 UTC, cùng flow_id 1261281329567389. Một số lượt trước còn phát sinh alert muộn khi stream hết thời gian chờ.

Biện pháp thêm khoảng nghỉ giúp kiểm tra thành công trong lần đó, không phải giải pháp đảm bảo loại bỏ packet reordering. Cần thử nhiều lượt, đối chiếu packet loss/reordering và có thể so sánh với mirror target trực tiếp ENI trong điều kiện lab cho phép. Không kết luận hệ thống phát hiện mọi mẫu chỉ từ một lần thành công.

### Minh chứng

- [Ảnh và log kiểm thử](../../evidence/week-02/mirroring-alert-test/)
- PCAP được tạo trên Sensor ở /tmp/positive-test.pcap; chưa xác nhận đã tải về hoặc lưu riêng. Không đưa PCAP chứa nội dung mạng lên GitHub công khai.

## 5. Unix command socket sau khi khởi động lại Sensor

### Dấu hiệu

```text
Unable to connect socket to /var/run/suricata/suricata-command.socket
failed to create socket directory /var/run/suricata/: Permission denied
Unable to create unix command socket
```

Dịch vụ vẫn active và engine đã hoạt động, nhưng lệnh suricatasc không truy cập được socket để quản trị và lấy thống kê.

### Nguyên nhân và hướng xử lý

/run là thư mục runtime, thường được tạo mới khi khởi động hệ thống. Tiến trình Suricata chạy dưới quyền suricata sau khi hạ quyền, nên không tự tạo được thư mục cần thiết trong /run với cấu hình đã dùng.

Thêm drop-in thay vì chỉnh service file của package:

Đường dẫn: /etc/systemd/system/suricata.service.d/runtime-directory.conf

```ini
[Service]
ExecStartPre=/usr/bin/install -d -o suricata -g suricata -m 0750 /run/suricata
```

```mermaid
flowchart TD
    A["Khởi động hoặc restart service"] --> B["ExecStartPre tạo /run/suricata"]
    B --> C["Owner/group suricata, mode 0750"]
    C --> D["Suricata khởi tạo engine"]
    D --> E["Tạo Unix command socket"]
    E --> F["suricatasc truy vấn trạng thái"]
```

Lệnh kiểm tra:

```bash
sudo systemctl daemon-reload
sudo systemctl restart suricata
sudo systemctl status suricata --no-pager -n 10
sudo ls -lh /run/suricata/
sudo suricatasc -c ruleset-stats
```

Kết quả ngày 17/12/2026: restart lúc 16:24:15 UTC, engine started lúc 16:24:32, socket xuất hiện với owner/group suricata, ruleset nạp 53.766 luật, 0 failed và 0 skipped. Đã xác nhận sau restart dịch vụ, chưa kiểm tra độc lập bằng một lần reboot EC2 mới.

Không dùng chmod 777 hoặc chạy toàn bộ Suricata dưới root chỉ để chữa lỗi socket.

- [Drop-in đã lưu](../../sensor/runtime-directory.conf)
- [Minh chứng khắc phục socket](../../evidence/week-02/suricata-setup/screenshots/13-runtime-socket-fixed.png)

## 6. Kiểm tra triển khai

- Kiểm tra đúng máy bằng hostname trước khi chạy lệnh (Client, Web hay Sensor).
- Mỗi bước cần có kết quả xác nhận riêng: kết nối gốc, NLB health, gói VXLAN, HTTP event và alert.
- Khi service báo active nhưng lệnh quản trị lỗi, cần đọc journal và kiểm tra socket chứ không chỉ nhìn trạng thái systemd.
- Không coi kết quả kiểm thử dương tính là bằng chứng một cuộc tấn công thật đã thành công.

