# Kiểm thử Traffic Mirroring và cảnh báo IDS

## 1. Mục đích và phương pháp

Tách riêng hai yêu cầu để tránh nhầm lẫn giữa việc nhận gói và phát hiện dấu hiệu tấn công.

| Phép kiểm tra | Mục đích | Điều kiện đạt |
|---|---|---|
| HTTP thông thường | Kiểm tra Client truy cập Web | HTTP 200 |
| Traffic Mirroring | Kiểm tra Sensor nhận bản sao | Có VXLAN UDP 4789 với IP bên trong đúng |
| Phân tích HTTP | Kiểm tra Suricata giải mã bản sao | Có event HTTP trong eve.json |
| Negative Test | Kiểm tra nội dung không khớp luật đang xét | Không phát sinh SID 2100498 trong flow kiểm thử |
| Positive Test | Kiểm tra nội dung khớp signature ET Open | Có alert SID 2100498 và đối chiếu được flow |

```mermaid
flowchart TD
    A["Client gửi HTTP request"] --> B["Web trả HTTP response"]
    A --> C["Mirror HTTP hai chiều"]
    B --> C
    C --> D["Sensor nhận VXLAN UDP 4789"]
    D --> E["Suricata giải mã và phân tích"]
    E --> F["HTTP event trong eve.json"]
    E --> G{"Nội dung khớp signature?"}
    G -->|Có| H["Alert trong eve.json và fast.log"]
    G -->|Không| I["Không có alert của signature đang xét"]
```

## 2. Kiểm tra bản sao VXLAN

Trên Sensor:

```bash
sudo timeout 90 tcpdump -nn -i ens5 -s 0 -vv -c 12 'udp dst port 4789'
```

Trong lúc Sensor bắt gói, trên Client:

```bash
for i in 1 2 3; do
  curl -s -o /dev/null -w 'HTTP Status: %{http_code}\n' "http://10.20.1.20/?lab-test=$i"
done
```

Kết quả ngày 17/12/2026:

| Thông tin | Quan sát thực tế |
|---|---|
| HTTP | 3 phản hồi 200 |
| Outer IP/UDP (ví dụ) | 10.20.1.20:65412 → 10.20.2.20:4789 |
| VXLAN VNI | 6617414 |
| Inner TCP request (ví dụ) | 10.20.1.10:50836 → 10.20.1.20:80 |
| Inner TCP response | 10.20.1.20:80 → 10.20.1.10:50836 |
| tcpdump | 12 captured, 30 received by filter, 0 dropped by kernel |

Số 12 là giới hạn đặt ở lệnh tcpdump, không phải toàn bộ số gói của bài thử.

Kiểm tra HTTP event và bộ đếm decoder trên Sensor:

```bash
sudo jq -c 'select(.event_type == "http")' /var/log/suricata/eve.json | tail -n 5
sudo jq -c 'select(.event_type == "stats") | .stats.decoder | {pkts, bytes, vxlan, tcp, udp, ipv4}' /var/log/suricata/eve.json | tail -n 1
```

Kết quả snapshot:

```json
{"pkts":30,"bytes":5685,"vxlan":30,"tcp":30,"udp":30,"ipv4":60}
```

Trong eve.json có ba HTTP event tương ứng với URL /?lab-test=1, /?lab-test=2 và /?lab-test=3, đều có status 200 và pkt_src là vxlan encapsulation. Đây là minh chứng riêng rằng Suricata đã giải mã được bản sao, chưa cần dựa vào alert.

## 3. Kiểm thử signature có kiểm soát

Sử dụng hai tệp văn bản tĩnh được đặt trên Nginx trong mạng lab. Không thực thi lệnh hệ thống thông qua HTTP và không khai thác lỗ hổng thật.

| Tệp | Nội dung | Vai trò |
|---|---|---|
| normal.txt | service healthy | Mẫu đối chứng |
| positive.txt | uid=0(root) | Mẫu mô phỏng phản hồi khớp signature |

Luật tìm thấy trong ruleset đã cài:

```text
alert ip any any -> any any (msg:"GPL ATTACK_RESPONSE id check returned root"; content:"uid=0|28|root|29|"; classtype:bad-unknown; sid:2100498; rev:7; metadata:created_at 2010_09_23, confidence Medium, signature_severity Informational, updated_at 2019_07_26;)
```

| Thành phần | Ý nghĩa |
|---|---|
| alert | Sinh cảnh báo khi điều kiện của luật thỏa mãn |
| ip any any -> any any | Không giới hạn luật này vào một cặp IP/cổng cụ thể |
| content | Tìm mẫu byte; 28 và 29 ở hệ hex tương ứng với dấu ngoặc tròn |
| sid:2100498 | ID của signature |
| rev:7 | Phiên bản của luật |
| classtype | Phân loại cảnh báo |

## 4. Negative Test

HTTP event thực tế của mẫu normal.txt:

| Trường | Giá trị |
|---|---|
| Thời gian UTC | 2026-12-17 16:01:12.890283 |
| flow_id | 159213362069444 |
| Source | 10.20.1.10 |
| Destination | 10.20.1.20 |
| HTTP | GET /normal.txt, status 200 |
| pkt_src | vxlan encapsulation |

Ở lần kiểm tra ban đầu, số alert SID 2100498 là 0. Tuy nhiên, có cảnh báo TCP stream khác (SID 2210010). Không nên kết luận toàn bộ lưu lượng bình thường không có bất kỳ cảnh báo nào.

Có thể kiểm tra lại riêng flow Negative Test trên Sensor:

```bash
sudo jq -c 'select(.flow_id == 159213362069444 and .event_type == "alert" and .alert.signature_id == 2100498)' /var/log/suricata/eve.json | wc -l
```

Kết quả mong đợi là 0; lệnh đối chiếu riêng flow này cần được xác nhận nếu tiếp tục phiên lab.

## 5. Positive Test và đối chiếu sự kiện

Một số lượt curl nhanh ban đầu chưa tạo alert ngay. Sau khi thử kiểm tra TCP có khoảng nghỉ giữa quá trình kết nối, gửi dữ liệu và kết thúc kết nối, lần kiểm thử /positive.txt?lab-retest=2 tạo được cả HTTP event và alert.

```mermaid
sequenceDiagram
    participant C as Client
    participant W as Web
    participant S as Sensor
    C->>W: Kết nối TCP
    Note over C,W: Chờ 1 giây trong lượt thử lại
    C->>W: GET /positive.txt?lab-retest=2
    W-->>C: HTTP 200 - uid=0(root)
    W-->>S: Bản sao VXLAN qua NLB
    S->>S: HTTP event và đối chiếu signature
    Note over C,W: Chờ 2 giây trước khi đóng
    S->>S: Ghi alert SID 2100498
```

Sơ đồ biểu diễn logic phép thử; toàn bộ request và response phù hợp filter đều được mirror, không chỉ riêng response.

| Trường | HTTP event | Alert |
|---|---|---|
| Timestamp UTC | 16:09:25.031782 | 16:09:27.034479 |
| flow_id | 1261281329567389 | 1261281329567389 |
| Chiều | Client → Web | Web → Client |
| Source | 10.20.1.10:53826 | 10.20.1.20:80 |
| Destination | 10.20.1.20:80 | 10.20.1.10:53826 |
| pkt_src | vxlan encapsulation | vxlan encapsulation |
| Kết quả | GET, HTTP 200 | SID 2100498, severity 2 |

Alert có nội dung GPL ATTACK_RESPONSE id check returned root, category Potentially Bad Traffic, action allowed, app_proto http. Hai sự kiện cùng flow_id nên có thể liên hệ cảnh báo với đúng kết nối HTTP.

Chênh lệch thời điểm ghi log khoảng 2 giây trong lần này, nhưng không dùng làm số đo độ trễ riêng của IDS vì phép thử có chủ động chèn khoảng nghỉ.

```bash
sudo jq -c 'select(.flow_id == 1261281329567389 and (.event_type == "http" or .event_type == "alert"))' /var/log/suricata/eve.json
sudo grep -F '[1:2100498:7]' /var/log/suricata/fast.log
```

## 6. Kết luận và giới hạn

- Đã xác nhận độc lập việc nhận VXLAN, phân tích HTTP và phát sinh cảnh báo bằng ruleset đã cài.
- Alert action allowed phù hợp với IDS giám sát thụ động; không chặn kết nối gốc.
- Mẫu mô phỏng là chuỗi tĩnh, không chứng minh Web bị xâm nhập.
- Có hiện tượng sai thứ tự gói TCP và alert đến muộn; chưa đo tỷ lệ phát hiện trên tập thử đủ lớn. Xem [ghi chú xử lý lỗi](troubleshooting.md).
- Chưa gửi/đối chiếu alert trên CloudWatch Logs và S3 ở Tuần 2.

## 7. Mã nguồn và minh chứng

- [Kịch bản kiểm thử](../../tests/README.md)
- [HTTP test script](../../tests/http_test.py)
- [Ảnh kiểm thử](../../evidence/week-02/mirroring-alert-test/screenshots/)
- [EVE alert](../../evidence/week-02/mirroring-alert-test/logs/eve-alert.jsonl)
- [Fast alert](../../evidence/week-02/mirroring-alert-test/logs/fast-alert.log)
- [Flow correlation](../../evidence/week-02/mirroring-alert-test/logs/flow-correlation.jsonl)
- Commit kiểm thử: [1926ef1](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/1926ef1)
- Commit lưu log và mã nguồn: [ca1770c](https://github.com/Yhucyor/suricata-ids-traffic-mirroring/commit/ca1770c)

## 8. Tài liệu tham khảo

- [Suricata – EVE JSON](https://docs.suricata.io/en/suricata-8.0.8/output/eve/index.html)
- [Suricata – Meta keywords](https://docs.suricata.io/en/suricata-8.0.2/rules/meta.html)
- [AWS – Traffic mirror targets](https://docs.aws.amazon.com/vpc/latest/mirroring/traffic-mirroring-targets.html)
