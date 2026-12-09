# Suricata IDS với VPC Traffic Mirroring

Môn: Cloud Computing đợt 2 – HK1 2026-2027 | GVHD: Huỳnh Xuân Phụng
Sinh viên: Nguyễn Trọng Thức – 24110349

## Mục tiêu
Mirror traffic từ EC2 Nitro sang sensor Suricata, phát hiện tấn công bằng
signature (ET Open), đẩy cảnh báo lên CloudWatch/S3.

## Cấu trúc repo
- docs/      tài liệu thiết kế, ghi chú, worklog
- iac/       CloudFormation templates
- sensor/    cấu hình Suricata, CloudWatch agent
- tests/     kịch bản tấn công thử nghiệm
- evidence/  ảnh chụp màn hình
- scripts/   script hỗ trợ

## Tiến độ
- [ ] Tuần 1: Thiết kế + nền tảng
- [ ] Tuần 2: Triển khai lõi
- [ ] Tuần 3: Tích hợp, giám sát, IaC
- [ ] Tuần 4: Kiểm thử, dọn dẹp, báo cáo