# Suricata IDS – Nguyên lý phát hiện theo chữ ký

> Tài liệu kỹ thuật Tuần 2. Phân tích vai trò của Sensor, quy trình xử lý gói tin, ruleset và log cảnh báo trong đồ án.

## 1. IDS, IPS và NSM

| Khái niệm | Chức năng |
|---|---|
| IDS (Intrusion Detection System) | Giám sát lưu lượng, phát hiện dấu hiệu đáng ngờ và sinh cảnh báo. |
| IPS (Intrusion Prevention System) | Phát hiện và có thể chặn lưu lượng khi hoạt động inline với chính sách thích hợp. |
| NSM (Network Security Monitoring) | Thu thập và phân tích thông tin mạng để phục vụ điều tra, giám sát. |
| Signature-based detection | So khớp dữ liệu với điều kiện trong bộ luật nhận biết. |
| Anomaly-based detection | Tìm hành vi lệch khỏi mô hình hoặc đường cơ sở đã xác định. |

Đồ án dùng Suricata ở chế độ IDS thụ động. NLB chỉ đưa bản sao VXLAN đến Sensor; Suricata không đứng giữa Client và Web để chặn HTTP gốc. Vì vậy một cảnh báo có action allowed vẫn phù hợp với mục tiêu của Tuần 2.

## 2. Các thành phần xử lý

```mermaid
flowchart TD
    A["Gói VXLAN trên ens5"] --> B["AF_PACKET capture"]
    B --> C["Packet decoder<br/>Outer UDP và VXLAN"]
    C --> D["Giải mã inner Ethernet / IP / TCP"]
    D --> E["Flow tracking và TCP reassembly"]
    E --> F["Nhận diện giao thức và phân tích HTTP"]
    F --> G["Detection Engine / Ruleset"]
    D -.->|"Một số luật kiểm tra gói"| G
    E -.->|"Một số luật kiểm tra stream"| G
    F --> H["HTTP event trong eve.json"]
    G --> I{"Khớp điều kiện luật?"}
    I -->|"Có"| J["Alert trong eve.json và fast.log"]
    I -->|"Không"| K["Không sinh alert của luật đó"]
```

Đây là sơ đồ khái quát; các engine có thể phối hợp với nhau tùy loại luật và dữ liệu. Không phải mọi rule đều cần phân tích HTTP trước khi phát hiện.

| Thành phần | Nhiệm vụ |
|---|---|
| AF_PACKET | Cơ chế bắt gói mạng của Linux; đọc gói từ interface ens5. |
| BPF filter | Giới hạn gói được chuyển vào quá trình phân tích. |
| VXLAN decoder | Nhận biết và giải mã lớp đóng gói để tiếp cận gói bên trong. |
| Flow tracking | Quản lý trạng thái của các phiên mạng. |
| TCP reassembly | Tái dựng dữ liệu TCP từ những segment nhận được. |
| Application-layer parser | Phân tích thông tin giao thức ứng dụng, ví dụ HTTP. |
| Detection Engine | Đánh giá điều kiện chữ ký trên dữ liệu thích hợp. |
| Output | Ghi event, alert, thống kê và log phục vụ kiểm tra. |

## 3. Cấu hình thực tế

| Thông số | Giá trị |
|---|---|
| Hệ điều hành | Ubuntu 24.04.5 LTS |
| Suricata | 8.0.9 RELEASE |
| Suricata-update | 1.3.8 |
| Capture mode | AF_PACKET_DEV |
| Interface | ens5 |
| BPF filter | udp dst port 4789 |
| cluster-id | 99 |
| cluster-type | cluster_flow |
| VXLAN | Enabled, UDP 4789 |
| HOME_NET | [10.20.1.20/32] |
| EXTERNAL_NET | !$HOME_NET |
| default-rule-path | /var/lib/suricata/rules |
| rule-files | suricata.rules |

### Vì sao HOME_NET là 10.20.1.20/32?

HOME_NET biểu thị phạm vi mạng hoặc máy được bảo vệ theo các rule sử dụng biến này. Đồ án tập trung giám sát Web Server nên đặt đúng một IP Web, không phải toàn bộ VPC. EXTERNAL_NET là phần ngoài phạm vi HOME_NET; trong lab Client 10.20.1.10 cũng thuộc phạm vi đó, dù không phải máy ngoài Internet.

HOME_NET không thay thế Security Group hoặc Mirror Filter. Các rule dùng any any thay vì HOME_NET có thể đánh giá lưu lượng ngoài cách phân loại trên.

### Vì sao BPF chỉ chọn UDP 4789?

Sensor nhận traffic quản trị riêng và bản sao VXLAN. Lọc cổng UDP đích 4789 giúp tập trung vào dữ liệu sao chép, giảm thu thập traffic không liên quan. Bộ lọc này tác động trên lớp gói ngoài; TCP/80 thuộc lớp bên trong VXLAN.

## 4. ET Open và cấu trúc chữ ký

ET Open là nguồn luật phát hiện mở được sử dụng cùng Suricata. Suricata-update giúp quản lý, tải và tạo ruleset được nạp bởi engine.

| Kết quả sau cập nhật, nạp luật | Giá trị |
|---|---:|
| rules_loaded | 53.766 |
| rules_failed | 0 |
| rules_skipped | 0 |

Con số này là thống kê của thời điểm kiểm thử, có thể thay đổi khi cập nhật ruleset. Một luật được nạp thành công không có nghĩa sẽ phát hiện mọi tấn công thuộc loại đó.

### Luật đã dùng để kiểm thử

Luật thực tế có SID 2100498, rev 7, với điều kiện content chứa chuỗi uid=0(root). Mã hex 28 và 29 trong cú pháp luật tương ứng dấu ngoặc mở và đóng.

| Thành phần | Ý nghĩa |
|---|---|
| alert | Sinh cảnh báo khi thỏa điều kiện. |
| ip any any -> any any | Phạm vi header của luật ở mức IP, không cố định địa chỉ và cổng. |
| msg | Nội dung mô tả cảnh báo. |
| content | Mẫu dữ liệu cần so khớp. |
| classtype | Phân loại cho cảnh báo. |
| sid | ID của chữ ký. |
| rev | Phiên bản sửa đổi của chữ ký. |

Trong đồ án, file văn bản positive.txt chứa đúng chuỗi mô phỏng nói trên. Không có thao tác khai thác hay cấp quyền root thực tế; cảnh báo chỉ xác nhận dữ liệu so khớp mẫu chữ ký.

## 5. Các loại log cần đọc

| File | Vai trò |
|---|---|
| /var/log/suricata/eve.json | Các event JSON Lines: HTTP, alert, stats và các loại được bật khác. |
| /var/log/suricata/fast.log | Cảnh báo dạng văn bản, dễ xem nhanh. |
| /var/log/suricata/stats.log | Thống kê xử lý gói và hoạt động engine. |
| /var/log/suricata/suricata.log | Khởi động, thông báo và lỗi của Suricata. |

Các trường quan trọng trong EVE:

- timestamp: thời điểm event.
- event_type: loại event (http, alert, stats...).
- flow_id: ID để liên hệ event thuộc cùng flow trong log Suricata; không phải mã cảnh báo.
- pkt_src: nguồn dữ liệu sự kiện, chẳng hạn vxlan encapsulation hoặc stream (flow timeout).
- src_ip, dest_ip, src_port, dest_port: thông tin chiều lưu lượng của event.
- alert.signature_id, alert.signature, alert.action: luật phát hiện và hành động được ghi.

## 6. Kiểm tra trạng thái dịch vụ

```bash
sudo systemctl status suricata --no-pager
sudo suricatasc -c iface-list
sudo suricatasc -c capture-mode
sudo suricatasc -c ruleset-stats
```

Lệnh suricatasc truy vấn thông qua Unix command socket; nó khác với luồng packet capture. Một lỗi socket không đồng nghĩa engine đã dừng (xem [troubleshooting.md](troubleshooting.md)).

