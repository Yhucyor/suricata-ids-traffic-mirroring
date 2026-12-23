# Suricata IDS với VPC Traffic Mirroring

**Môn:** Cloud Computing đợt 2 – HK1 2026–2027  
**GVHD:** Huỳnh Xuân Phụng  
**Sinh viên:** Nguyễn Trọng Thức – 24110349  
**Môi trường:** AWS Academy Learner Lab | Region: us-east-1

## 1. Giới thiệu

Dự án xây dựng hệ thống phát hiện xâm nhập mạng (IDS) trên AWS bằng Suricata và VPC Traffic Mirroring. Lưu lượng mạng từ EC2 Web Server được sao chép đến một EC2 Sensor độc lập để phân tích bằng Suricata và các signature, trong đó có bộ luật ET Open. Cảnh báo được ghi vào EVE JSON và chuyển lên Amazon CloudWatch Logs để theo dõi, tìm kiếm và phân tích tập trung.

Dự án triển khai trong mạng lab riêng, sử dụng kịch bản HTTP mô phỏng để kiểm thử khả năng phát hiện, đánh giá độ ổn định của Traffic Mirroring và khả năng tự phục hồi sau khi Sensor khởi động lại. Lưu trữ log trên S3, hoàn thiện IaC và kiểm thử tổng thể là các công việc tiếp theo.

## 2. Mục tiêu

- Thiết kế hạ tầng mạng AWS, EC2, Security Group và IAM theo giới hạn Learner Lab.
- Triển khai VPC Traffic Mirroring từ EC2 hỗ trợ Nitro đến Suricata Sensor.
- Cài đặt Suricata, bộ luật phát hiện và dịch vụ kiểm tra trạng thái.
- So sánh phương án Traffic Mirror Target qua Network Load Balancer (NLB) và Direct ENI.
- Chuyển tiếp cảnh báo Suricata tới CloudWatch Logs bằng CloudWatch Agent.
- Kiểm tra khả năng lọc log, độ trễ tiếp nhận và khả năng phục hồi sau reboot.
- Tích hợp Amazon S3 để lưu trữ log/bằng chứng theo kế hoạch, hoàn thiện tài liệu, tự động hóa và đánh giá chi phí.

## 3. Kiến trúc hệ thống

### 3.1. Kiến trúc vận hành hiện tại

```mermaid
flowchart TD
    subgraph VPC["suricata-vpc — 10.20.0.0/16"]
        subgraph APP["App subnet — 10.20.1.0/24"]
            C["EC2 Client — 10.20.1.10"]
            W["EC2 Web Server — 10.20.1.20"]
            C -->|HTTP TCP 80| W
        end
        subgraph MON["Monitor subnet — 10.20.2.0/24"]
            S["EC2 Suricata Sensor — 10.20.2.20"]
            E["eve.json"]
            A["CloudWatch Agent"]
            H["Health service — TCP 8081"]
            S --> E
            S --- H
            E --> A
        end
        W -->|VPC Traffic Mirroring - Direct ENI, VXLAN UDP 4789| S
    end
    A -->|Alert-only, HTTPS TCP 443| CW["Amazon CloudWatch Logs"]
    CW --> Q["CloudWatch Logs Insights"]
    E -.->|Kế hoạch tích hợp| B["Amazon S3"]
```

**Phương án ban đầu:** Web Server ENI → VPC Traffic Mirroring → NLB nội bộ → Suricata Sensor.

**Phương án được sử dụng trong các lần kiểm thử mới nhất:** Web Server ENI → VPC Traffic Mirroring → Direct ENI của Sensor. Phương án này được lựa chọn sau thí nghiệm so sánh packet reordering ở Week 3. NLB vẫn là một thành phần đã triển khai và đánh giá của dự án; không khẳng định tài nguyên NLB đã được xóa.

Suricata hoạt động theo mô hình IDS thụ động trên lưu lượng được mirror. Hệ thống không nằm inline trong đường truyền HTTP, vì vậy kết quả alert không đồng nghĩa với chặn kết nối.

### 3.2. Thành phần hạ tầng

| Thành phần | Thông tin |
| --- | --- |
| Region | us-east-1 (N. Virginia) |
| VPC | suricata-vpc – 10.20.0.0/16 |
| App subnet | 10.20.1.0/24 |
| Monitor subnet | 10.20.2.0/24 |
| EC2 Client | suricata-client – 10.20.1.10, Amazon Linux 2023 |
| EC2 Web Server | suricata-web – 10.20.1.20, Amazon Linux 2023, nginx |
| EC2 Sensor | suricata-sensor – 10.20.2.20, Ubuntu 24.04 LTS |
| IAM | LabRole / LabInstanceProfile |
| Sensor interface | ens5 |
| Capture mode | AF_PACKET_DEV |
| Health service | TCP 8081, endpoint /health |

Hạ tầng được triển khai trong AWS Learner Lab. Các ID tài nguyên và địa chỉ IP có thể thay đổi nếu triển khai lại; cần kiểm tra cấu hình thực tế trước khi sử dụng các script.

### 3.3. Luồng kết nối

| Nguồn | Đích | Giao thức | Chức năng |
| --- | --- | --- | --- |
| Client | Web Server | TCP 80 | HTTP request/response kiểm thử |
| Web Server ENI | Sensor ENI (đích hiện tại) | UDP 4789 | VPC Traffic Mirroring – VXLAN |
| NLB | Sensor (phương án NLB đã thử) | UDP 4789 | Chuyển tiếp mirrored traffic |
| NLB / kiểm tra local | Sensor health service | TCP 8081 | Kiểm tra trạng thái Sensor |
| Sensor | CloudWatch Logs | TCP 443 | Chuyển tiếp cảnh báo |
| Sensor | S3 | TCP 443 | Lưu trữ log theo kế hoạch (chưa xác minh luồng tải lên) |

## 4. Công nghệ và cấu hình chính

- **AWS:** Amazon VPC, EC2, VPC Traffic Mirroring, Elastic Load Balancing (NLB), IAM, CloudWatch Logs, S3, Systems Manager Session Manager.
- **Suricata:** ghi nhận và phân tích mirrored traffic, kiểm tra signature và xuất log EVE JSON.
- **ET Open rules:** bộ luật phát hiện được sử dụng cùng các rule khác của Suricata.
- **CloudWatch Agent:** đọc và lọc log JSON, chuyển tiếp cảnh báo.
- **Linux/systemd:** chạy Suricata, CloudWatch Agent và dịch vụ health tự động.
- **Bash, PowerShell, AWS CLI, jq:** triển khai, kiểm tra, truy vấn và tổng hợp kết quả.
- **Git/GitHub:** quản lý cấu hình, script, tài liệu và bằng chứng.

### 4.1. Suricata Sensor

| Thuộc tính | Giá trị quan sát được |
| --- | --- |
| Suricata | 8.0.9 |
| Capture interface | ens5 |
| Capture mode | AF_PACKET_DEV |
| Rules loaded | 53.766 |
| Rules failed / skipped | 0 / 0 |
| Log file | /var/log/suricata/eve.json |
| Health check | http://127.0.0.1:8081/health |
| Health response | HTTP 200, status healthy |

Các file cấu hình Sensor được lưu trong [sensor/](sensor/).

### 4.2. CloudWatch Integration

| Thuộc tính | Giá trị |
| --- | --- |
| CloudWatch Agent version | 1.300075.0b2061 |
| Runtime user | cwagent |
| Log Group | /aws/lab/suricata-ids/alerts |
| Log Stream template | suricata-sensor-{instance_id} |
| Retention tại thời điểm kiểm tra | 60 ngày |
| Event filter | event_type = alert |
| Force flush interval | 5 giây |

Agent được cấp ACL r-x trên thư mục log và r-- trên file eve.json cho user cwagent. Cấu hình trong repository: [cloudwatch-agent-config.json](sensor/cloudwatch-agent-config.json). Tài liệu triển khai chi tiết: [CloudWatch Integration](docs/week-03/cloudwatch-integration.md).

S3 bucket đã được chuẩn bị trong hạ tầng giai đoạn đầu. Chưa xác nhận việc chuyển tiếp/lưu trữ log Suricata lên S3 qua hạng mục 4 của Week 3.

## 5. Kịch bản kiểm thử

Các thử nghiệm được thực hiện trong VPC của dự án, không tác động đến hệ thống bên ngoài.

- Negative Test: truy cập normal.txt, response service healthy.
- Positive Test: truy cập positive.txt, response mô phỏng uid=0(root).
- Signature mục tiêu: GPL ATTACK_RESPONSE id check returned root, SID 2100498.
- Dùng Run ID, timestamp, flow ID và cổng nguồn để đối chiếu HTTP event, alert local và CloudWatch.

Script kiểm thử: [cloudwatch-e2e-test.sh](tests/cloudwatch-e2e-test.sh).

Sau khi đưa script lên EC2 Client, kiểm tra địa chỉ Web Server trong file rồi chạy **trên Client**, không chạy trên Sensor hoặc PowerShell:

```bash
# Kiểm thử thông thường
bash cloudwatch-e2e-test.sh

# Kiểm thử sau reboot Sensor
bash cloudwatch-e2e-test.sh reboot
```

Script tạo lưu lượng HTTP kiểm thử. Đánh giá PASS/FAIL phải dựa trên log Suricata và kết quả CloudWatch. Chuỗi response dùng mô phỏng không phải bằng chứng Web Server bị chiếm quyền root.

Truy vấn phân tích đã lưu: [cloudwatch-logs-insights-queries.txt](scripts/cloudwatch-logs-insights-queries.txt).

## 6. Kết quả thực nghiệm chính

### 6.1. So sánh NLB và Direct ENI

| Phương án | Số flow quan sát packet reordering | Ghi chú |
| --- | ---: | --- |
| NLB – baseline | 7/10 | Thử nghiệm ban đầu |
| Direct ENI – baseline | 1/10 | Giảm so với baseline qua NLB |
| Direct ENI – mở rộng | 0/30 | Không quan sát reordering trong tập thử này |

Kết quả này hỗ trợ quyết định dùng Direct ENI trong lab. Số mẫu còn giới hạn; không kết luận Direct ENI luôn loại bỏ reordering trong mọi môi trường.

### 6.2. Alert-only Filtering

Phạm vi đối chiếu UTC: 17/12/2026 00:00 đến 23/12/2026 15:20.

| Sự kiện | Local | CloudWatch |
| --- | ---: | ---: |
| stats | 4285 | 0 |
| flow | 148 | 0 |
| alert | 74 | 74 |
| http | 62 | 0 |
| fileinfo | 62 | 0 |
| anomaly | 1 | 0 |
| **Tổng** | **4632** | **74** |

Giảm 4558 bản ghi, tương đương **98,40% số lượng bản ghi** gửi lên CloudWatch trong phạm vi thống kê. Đây không phải tỷ lệ giảm chi phí thực tế. Số lượng cảnh báo khớp theo tổng và năm nhóm signature, không phải kiểm chứng từng bản ghi.

### 6.3. End-to-End và phục hồi sau reboot

| Tiêu chí | Trước reboot | Sau reboot |
| --- | --- | --- |
| Positive Alerts local | 3/3 | 3/3 |
| Positive Alerts CloudWatch | 3/3 | 3/3 |
| Negative HTTP event local | Chưa xác minh | Đã xác minh |
| Negative alert SID 2100498 | 0 | 0 |
| Độ trễ ingestion trung bình (n=3) | 3,158 s | 3,132 s |
| Số alert lịch sử trong cùng khoảng thời gian | 74 | 74 |

Sensor reboot lúc 16:09 UTC ngày 23/12/2026. Sau reboot, Suricata, Suricata Health và CloudWatch Agent đều active, ACL trên file hiện tại và hash cấu hình Agent không thay đổi. Bốn test cases sau reboot đạt yêu cầu đối với signature mục tiêu (một Negative, ba Positive).

Độ trễ trung bình chênh lệch 26 ms giữa hai mẫu thử, chưa đủ để kết luận reboot cải thiện hiệu năng.

### 6.4. Dữ liệu và bằng chứng

- [Tổng hợp kết quả End-to-End](evidence/week-03/cloudwatch-integration/logs/e2e-results.csv)
- [Kết quả ingestion delay](evidence/week-03/cloudwatch-integration/logs/ingestion-delay.csv)
- [Thống kê các loại sự kiện](evidence/week-03/cloudwatch-integration/logs/event-statistics.csv)
- [Ảnh CloudWatch Integration](evidence/week-03/cloudwatch-integration/screenshots/)
- [Ảnh Packet Reordering](evidence/week-03/packet-reordering/screenshots/)
- [Ảnh Sensor Reboot Validation](evidence/week-03/sensor-reboot-validation/screenshots/)

CSV là số liệu tổng hợp lại từ kết quả thực nghiệm, không phải file raw log.

## 7. Cấu trúc repository

```text
suricata-ids/
├── README.md
├── docs/
│   ├── week-01/
│   │   ├── report.md
│   │   └── Suricata-IDS-AWS-Architecture-Phase1.png
│   ├── week-02/
│   └── week-03/
│       ├── cloudwatch-integration.md
│       ├── sensor-reboot-validation.md
│       ├── s3-log-storage.md
│       ├── troubleshooting.md
│       └── ...                         # Các tài liệu Week 3 khác
├── iac/                                # IaC / CloudFormation
├── sensor/
│   ├── README.md
│   ├── cloudwatch-agent-config.json
│   ├── health.py
│   ├── runtime-directory.conf
│   ├── suricata-health.service
│   └── suricata-network-config.txt
├── tests/
│   └── cloudwatch-e2e-test.sh
├── scripts/
│   └── cloudwatch-logs-insights-queries.txt
└── evidence/
    ├── week-01/
    ├── week-02/
    └── week-03/
        ├── infrastructure-review/
        ├── packet-reordering/
        ├── sensor-reboot-validation/
        └── cloudwatch-integration/
            ├── logs/
            │   ├── e2e-results.csv
            │   ├── event-statistics.csv
            │   └── ingestion-delay.csv
            └── screenshots/
```

Sơ đồ thư mục chỉ liệt kê các file quan trọng và một số thư mục đã biết; không thay thế kết quả tree thực tế.

## 8. Tiến độ dự án

Cập nhật theo kết quả triển khai đến 23/12/2026.

### Week 1 – Thiết kế và xây dựng hạ tầng

- [x] Tìm hiểu VPC Traffic Mirroring, EC2, NLB, Suricata, CloudWatch và S3.
- [x] Thiết kế sơ đồ kiến trúc và hạ tầng VPC/Subnet/Security Group.
- [x] Chuẩn bị IAM instance profile, S3 bucket và CloudWatch Log Group.
- [x] Tổng hợp tài liệu và bằng chứng hạ tầng.

### Week 2 – Triển khai chức năng lõi

- [x] Triển khai ba EC2 Client, Web Server và Sensor.
- [x] Cấu hình Web Server và kiểm tra HTTP.
- [x] Triển khai Traffic Mirroring với NLB.
- [x] Cài Suricata và bộ luật phát hiện.
- [x] Triển khai health service và kiểm thử cảnh báo local.

### Week 3 – Tích hợp, bảo mật, giám sát và tự động hóa

- [x] Hạng mục 1: Rà soát hạ tầng.
- [x] Hạng mục 2: Phân tích packet reordering và chuyển sang Direct ENI.
- [x] Hạng mục 3: Kiểm thử khả năng tự phục hồi của Suricata.
- [x] Hạng mục 4 (kỹ thuật): CloudWatch Integration, ACL, Alert-only Filtering, Logs Insights và End-to-End sau reboot.
- [x] Soạn tài liệu, script và số liệu tổng hợp cho hạng mục 4.
- [ ] Hoàn tất kiểm tra và Git commit/push cho hạng mục 4.
- [ ] Hạng mục 5: Tích hợp và kiểm thử lưu trữ log trên Amazon S3.
- [ ] Hoàn thiện, kiểm thử IaC/tự động hóa và tổng kết Week 3.

### Week 4 – Kiểm thử, tối ưu, dọn dẹp và báo cáo

- [ ] Kiểm thử hệ thống tổng thể.
- [ ] Đánh giá chi phí thực tế và tối ưu tài nguyên.
- [ ] Rà soát bảo mật, cấu hình và bằng chứng.
- [ ] Dọn dẹp tài nguyên theo quy định Learner Lab.
- [ ] Hoàn thiện báo cáo, worklog và video demo.

## 9. Giới hạn và hướng phát triển

- Chưa kiểm thử khả năng giữ ACL khi log rotation tạo file mới.
- Chưa đánh giá dài hạn, mất kết nối kéo dài hoặc nhiều lần reboot liên tiếp.
- Số lượng mẫu đo latency và packet reordering còn giới hạn.
- Chưa xác minh đầy đủ tính toàn vẹn từng bản ghi lịch sử.
- Chưa xác minh lưu trữ log S3 end-to-end, giám sát bằng metric/alarm hay IaC đầy đủ.
- Kết quả kiểm thử không đại diện cho tất cả signature hoặc mọi loại lưu lượng.
- Hướng tiếp theo: lưu trữ log, tương quan sự kiện, tự động hóa triển khai và đánh giá chi phí.

## 10. Đề bài và yêu cầu

Nội dung yêu cầu môn học được giữ lại từ README ban đầu.

**Sản phẩm dự kiến:**

Traffic Mirroring from a source EC2 (Nitro) to a Suricata EC2 via NLB/ENI; the ET Open ruleset; alerts pushed to CloudWatch/S3; an internal test-attack scenario.

**Yêu cầu SV:**

Specific requirements: Services: VPC Traffic Mirroring, EC2, ELB, CloudWatch, S3. The source instance must be a Nitro type that supports mirroring.

**Path to a large-scale special topic:**

- The 4-week course result is Phase 1 (a working version with report and evidence). The section below gives the special-topic name, Phase 2, Phase 3 and the research direction.
- Phases 2-3 are for the major design project, graduation special topic or student research; duration and group size are decided by the supervising lecturer.
- Any further development must keep the AWS Learner Lab constraints (regions, LabRole, instance limits, budget) and reuse the Phase 1 IaC/source code.
- The research part needs a research question, an experimental method, measurements on AWS and a comparison with alternative approaches.

**Path to a large-scale special topic (this topic):**

Large-scale special topic: A mini security operations center (SOC).

- **Phase 2:** correlating IDS alerts with system logs.
- **Phase 3:** automated response (isolating an instance).
- **Research:** signature-based detection vs. anomaly-based detection.

**4-week plan (each student at least 8 hours/week):**

- **Week 1:** study the services, design the architecture, draw the diagram, set up the foundation (VPC/IAM LabRole/S3...), and apply tags.
- **Week 2:** implement the core features on AWS and test each component.
- **Week 3:** integration, security, monitoring (CloudWatch), and automation/IaC where applicable.
- **Week 4:** overall testing, cost optimization, resource cleanup, and writing the report and demo.

**General requirements:**

- Groups of up to 2 students; complete within 4 weeks; submit a weekly worklog recording each student's role and number of hours.
- LLM/AI (ChatGPT, Claude, Amazon Q Developer, ...) may be used for reference, code generation and debugging, but all resources must be actually deployed and run on AWS Learner Lab. State clearly which parts were AI-assisted; students must be able to explain every configuration/piece of code at the oral examination.
- Use only regions us-east-1/us-west-2; use LabRole/LabInstanceProfile (do not create IAM users/roles); EC2 nano to large only, at most 9 instances and at most 32 vCPU running simultaneously per region; EBS at most 100 GB (gp2/gp3).
- Tag resources with Project/Owner; stop/delete resources after each session; report the final cost at the end of the round.
- Evidence: console/CLI screenshots (showing Account ID, Region and time), source code/templates on Git, report + architecture diagram, and a demo video of at most 10 minutes.

## 11. Ghi nhận sử dụng AI

ChatGPT được sử dụng để hỗ trợ giải thích kiến trúc, gợi ý cấu hình, debug lỗi, xây dựng script kiểm thử, truy vấn CloudWatch Logs Insights và tổng hợp tài liệu Markdown.

Việc triển khai, chạy lệnh kiểm thử, chụp bằng chứng và đo kết quả được thực hiện trên AWS Learner Lab bởi sinh viên. Các phần hỗ trợ AI cần được rà soát lại và giải thích tại buổi báo cáo. Không sử dụng kết quả mô phỏng thay cho số liệu triển khai thực tế.

Không đưa access key, secret access key, session token hoặc thông tin đăng nhập Learner Lab lên GitHub. Kiểm tra quyền chia sẻ repository và bằng chứng trước khi công bố.
