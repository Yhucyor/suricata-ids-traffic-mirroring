# Suricata IDS với VPC Traffic Mirroring

Môn: Cloud Computing đợt 2 – HK1 2026-2027 | GVHD: Huỳnh Xuân Phụng
Sinh viên: Nguyễn Trọng Thức – 24110349

## Mục tiêu
Mirror traffic từ EC2 Nitro sang sensor Suricata, phát hiện tấn công bằng
signature (ET Open), đẩy cảnh báo lên CloudWatch/S3.

## Cấu trúc repo

```text
.
├── README.md                                    # Tổng quan dự án 
├── docs/                                        # Tài liệu thiết kế, ghi chú, worklog
│   └── week-01/                                 # Ghi chú và sơ đồ kiến trúc tuần 1
│       ├── note.md                              # Tìm hiểu dịch vụ, thiết kế và kết quả dựng hạ tầng
│       └── Suricata-IDS-AWS-Architecture-Phase1.png sơ đồ kiến trúc
├── iac/                                         # CloudFormation templates
├── sensor/                                      # Cấu hình Suricata và CloudWatch Agent
├── tests/                                       # Kịch bản kiểm thử nội bộ
├── evidence/                                    # Ảnh chụp màn hình
│   └── week-01/
│       └── foundation/                          # Ảnh minh chứng hạ tầng tuần 1
│           ├── 00-lab-context.png
│           ├── 01-vpc.png
│           └── 02-subnets1.png
│           └── ..........
└── scripts/                                     # Script hỗ trợ triển khai và kiểm tra
```

## Tiến độ
- [x] Tuần 1: Thiết kế + nền tảng
- [ ] Tuần 2: Triển khai lõi
- [ ] Tuần 3: Tích hợp, giám sát, IaC
- [ ] Tuần 4: Kiểm thử, dọn dẹp, báo cáo

## Đề bài và yêu cầu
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