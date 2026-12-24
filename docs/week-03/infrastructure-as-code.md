# Week 3 – Infrastructure as Code (IaC) cho hệ thống Suricata IDS trên AWS

- **Môn học:** Cloud Computing đợt 2 – HK1 2026–2027.
- **Nhóm chủ đề:** Security & Compliance.
- **GVHD:** Huỳnh Xuân Phụng.
- **Sinh viên:** Nguyễn Trọng Thức – 24110349.
- **Môi trường:** AWS Learner Lab, Region us-east-1.
- **Công cụ IaC định hướng:** AWS CloudFormation.
- **Mốc tổng hợp:** 24/12/2026 (UTC).

> **Phạm vi và trạng thái:** Hạ tầng VPC, EC2, Traffic Mirroring, CloudWatch và S3 đã được triển khai, rà soát và kiểm thử trong AWS Learner Lab. Các script, cấu hình và systemd unit phục vụ vận hành đã được lưu trong repository. Nhật ký Git ghi nhận đường dẫn `iac/template.yaml` tồn tại dưới dạng untracked tại thời điểm kiểm tra, nhưng chưa có nội dung template, kết quả validation, CloudFormation stack ID, change set hoặc stack events để chứng minh toàn bộ hạ tầng được quản lý bằng CloudFormation. Tài liệu phân biệt rõ kết quả đã xác minh với thiết kế/quy trình IaC đề xuất; không tuyên bố stack đã triển khai thành công.

## Mục lục

- [1. Mục tiêu và phạm vi IaC](#1-mục-tiêu-và-phạm-vi-iac)
- [2. Kiến trúc và trạng thái hiện tại](#2-kiến-trúc-và-trạng-thái-hiện-tại)
- [3. Cấu trúc repository và quản lý mã nguồn](#3-cấu-trúc-repository-và-quản-lý-mã-nguồn)
- [4. Rà soát tài nguyên AWS](#4-rà-soát-tài-nguyên-aws)
- [5. Thiết kế CloudFormation template đề xuất](#5-thiết-kế-cloudformation-template-đề-xuất)
- [6. Quản lý cấu hình Sensor và tự động hóa](#6-quản-lý-cấu-hình-sensor-và-tự-động-hóa)
- [7. Phương án tiếp nhận hạ tầng hiện có](#7-phương-án-tiếp-nhận-hạ-tầng-hiện-có)
- [8. Quy trình kiểm tra và triển khai IaC](#8-quy-trình-kiểm-tra-và-triển-khai-iac)
- [9. Bảo mật, quản lý thay đổi và phục hồi](#9-bảo-mật-quản-lý-thay-đổi-và-phục-hồi)
- [10. Tiêu chí nghiệm thu và minh chứng](#10-tiêu-chí-nghiệm-thu-và-minh-chứng)
- [11. Đánh giá, hạn chế và hướng phát triển](#11-đánh-giá-hạn-chế-và-hướng-phát-triển)
- [12. Kết luận và tài liệu tham khảo](#12-kết-luận-và-tài-liệu-tham-khảo)

## 1. Mục tiêu và phạm vi IaC

Infrastructure as Code là phương pháp mô tả tài nguyên hạ tầng bằng mã nguồn để có thể rà soát, quản lý phiên bản và thực hiện các thao tác tạo/cập nhật tài nguyên có kiểm soát. Trong dự án, CloudFormation được chọn làm hướng quản lý hạ tầng AWS, đồng thời kết hợp script, cấu hình Linux và systemd để quản lý phần mềm trên EC2 Sensor.

### 1.1. Mục tiêu

- Chuyển thông số mạng, compute, Traffic Mirroring và tài nguyên log thành cấu hình có thể kiểm tra trong Git.
- Giảm các thao tác tạo tài nguyên thủ công khi tái triển khai dự án.
- Tách thông tin phụ thuộc AWS Learner Lab, ví dụ AMI, LabInstanceProfile, tên bucket và ENI, khỏi logic triển khai khi phù hợp.
- Quản lý rõ mối quan hệ phụ thuộc giữa VPC, subnet, SG, EC2, source/filter/target/session của Traffic Mirroring.
- Giữ cấu hình Sensor, CloudWatch Agent và S3 automation nhất quán với mã nguồn repository.
- Hạn chế thay đổi ngoài ý muốn đối với hạ tầng hiện tại, dữ liệu log và checkpoint.
- Xây dựng quy trình validation, review, change set và kiểm thử thực tế trước khi công nhận IaC hoàn thành.

### 1.2. Phân biệt IaC và automation

| Lớp | Công nghệ | Trách nhiệm | Trạng thái |
| --- | --- | --- | --- |
| Provisioning | CloudFormation | Khai báo và quản lý tài nguyên AWS | Chưa xác minh template/stack |
| Configuration | Script, JSON, unit file | Cấu hình phần mềm Sensor | Đã triển khai các thành phần được ghi nhận |
| Runtime automation | systemd timer + Python | Xử lý và lưu alert tự động theo lịch | Đã kiểm thử |
| State vận hành | checkpoint, pending snapshot, file lock | Tiến độ xử lý log | Đã kiểm thử |
| Version control | Git | Quản lý file, lịch sử thay đổi, evidence | Đã sử dụng |

Việc scheduler tự chạy và khôi phục sau reboot chứng minh automation ở tầng vận hành. Điều đó không tự chứng minh EC2, VPC hoặc S3 được tạo bằng template CloudFormation.

## 2. Kiến trúc và trạng thái hiện tại

### 2.1. Kiến trúc AWS đã kiểm chứng

```mermaid
flowchart TB
    subgraph VPC["suricata-vpc - 10.20.0.0/16"]
        subgraph APP["App subnet - 10.20.1.0/24"]
            C["Client EC2<br/>10.20.1.10"]
            W["Web EC2 / nginx<br/>10.20.1.20"]
            C <-->|HTTP TCP 80| W
        end
        subgraph MON["Monitor subnet - 10.20.2.0/24"]
            S["Sensor EC2 / ENI<br/>10.20.2.20"]
            E["Suricata / eve.json"]
            A["CloudWatch Agent"]
            T["systemd timer + scheduler"]
            U["S3 uploader"]
            S --> E
            E --> A
            E --> T
            T --> U
        end
        W ==>|Direct ENI - VXLAN UDP 4789| S
    end
    A -->|HTTPS| CW["CloudWatch Logs"]
    U -->|HTTPS| B["Amazon S3"]
    IAM["LabRole / LabInstanceProfile"] -. Instance credentials .-> S
```

**Hình 1.** Kiến trúc hiện tại, được đối chiếu từ kết quả Week 3. NLB là phương án ban đầu đã được kiểm thử, không nằm trên đường mirror Direct ENI cuối. Không có căn cứ trong tài liệu này để xác nhận NLB đã được xóa.

### 2.2. Sơ đồ quản lý cấu hình đề xuất

```mermaid
flowchart TD
    G["Git repository"] --> I["iac/template.yaml"]
    G --> C["sensor/ và scripts/"]
    I --> V["Syntax / schema validation"]
    V --> P["Review change set và quyền Lab"]
    P -->|Chỉ khi được duyệt| A["CloudFormation stack"]
    A --> R["AWS resources"]
    C --> D["Triển khai cấu hình lên EC2"]
    R --> D
    D --> E["Health / detection / CloudWatch / S3 E2E"]
    E --> F["Evidence, kết quả validation và commit"]
```

**Hình 2.** Quy trình đích đề xuất. Phần triển khai CloudFormation và nghiệm thu stack chưa có bằng chứng thực hiện ở mốc báo cáo.

## 3. Cấu trúc repository và quản lý mã nguồn

### 3.1. File liên quan

```text
suricata-ids/
├── README.md
├── iac/
│   └── template.yaml
├── sensor/
│   ├── cloudwatch-agent-config.json
│   ├── health.py
│   ├── runtime-directory.conf
│   ├── suricata-health.service
│   ├── suricata-network-config.txt
│   └── systemd/
│       ├── suricata-s3-upload.service
│       └── suricata-s3-upload.timer
├── scripts/
│   ├── cloudwatch-logs-insights-queries.txt
│   ├── upload-alerts-to-s3.py
│   └── scheduled-s3-upload.py
├── tests/
│   └── cloudwatch-e2e-test.sh
├── docs/
│   ├── week-01/
│   ├── week-02/
│   └── week-03/
│       ├── architecture.md
│       ├── cloudwatch-integration.md
│       ├── cloudwatch-logs.md
│       ├── infrastructure-as-code.md
│       ├── packet-reordering.md
│       ├── sensor-reboot-validation.md
│       ├── s3-log-storage.md
│       ├── troubleshooting.md
│       └── report.md
└── evidence/
    └── week-03/
        ├── infrastructure-review/
        ├── packet-reordering/
        ├── sensor-reboot-validation/
        ├── cloudwatch-integration/
        └── s3-log-storage/
```

Cây chỉ mô tả các file trọng tâm, không phải kết quả quét repo trực tiếp. Tệp `iac/template.yaml` được ghi nhận trong terminal Git status, nhưng chưa thể xác minh kích thước, nội dung hoặc trạng thái commit sau lần kiểm tra.

### 3.2. Bằng chứng repository

Các lần `git status` đã cung cấp trong quá trình triển khai có dòng:

```text
?? iac/template.yaml
```

Ký hiệu này cho biết file chưa được Git track tại thời điểm lệnh chạy; không cho biết file đã viết xong hay có nội dung hợp lệ. Không sử dụng riêng tên file để kết luận CloudFormation đã thực thi.

### 3.3. Kiểm tra file hiện tại trên Windows (cần thực hiện)

Chạy từ root repository trên PowerShell:

```powershell
Get-ChildItem .\iac\ -Recurse -File | Select-Object FullName, Length
git status --short -- iac
git ls-files -- iac
if (Test-Path .\iac\template.yaml) {
    Get-Item .\iac\template.yaml | Select-Object Name, Length, LastWriteTime
    Get-Content .\iac\template.yaml -Raw
    Get-FileHash .\iac\template.yaml -Algorithm SHA256
} else {
    Write-Host "Template not found"
}
```

Nếu Length = 0 hoặc nội dung chưa hoàn chỉnh, phải thiết kế template trước khi validation. Nếu có nội dung, đối chiếu từng Resource/Parameter với bảng ở mục 4 và kiến trúc Direct ENI. Không ghi đè template Phase 1 sẵn có trước khi xem nội dung và lịch sử Git.

## 4. Rà soát tài nguyên AWS

### 4.1. VPC và subnet

| Tài nguyên | Giá trị đã ghi nhận | Loại CloudFormation đề xuất |
| --- | --- | --- |
| VPC | suricata-vpc, CIDR 10.20.0.0/16 | AWS::EC2::VPC |
| App subnet | suricata-app-subnet, 10.20.1.0/24 | AWS::EC2::Subnet |
| Monitor subnet | suricata-monitor-subnet, 10.20.2.0/24 | AWS::EC2::Subnet |
| AZ | us-east-1a, hai subnet cùng AZ | Parameter / subnet property |
| MapPublicIpOnLaunch | False trên cả hai subnet tại lần rà soát | Subnet property |
| Internet Gateway | Có trong thiết kế hạ tầng ban đầu | AWS::EC2::InternetGateway và VPCGatewayAttachment |
| Route table / association | Định tuyến VPC; cấu hình thực tế cần trích xuất lại | AWS::EC2::RouteTable, Route, SubnetRouteTableAssociation |

![VPC và subnet](../../evidence/week-03/infrastructure-review/screenshots/01-vpc-subnet-review.png)

*Hình 3. Rà soát VPC/subnet hiện có; không phải ảnh CloudFormation stack.*

VPC ID ghi nhận: `vpc-015d40afe52f4cb24`. App subnet ID: `subnet-0d82cb9a23bb23e24`. Monitor subnet ID: `subnet-0cdba1a5596220e6f`. Chỉ dùng các ID làm giá trị đối chiếu hoặc tham số cho tài nguyên đã tồn tại. Tái tạo hạ tầng từ đầu sẽ sinh ID khác.

Chưa có bản dump đầy đủ route table cuối; việc tắt auto public IP không chứng minh không có public IPv4. Không tự thêm NAT Gateway, VPC endpoint hoặc route Internet chỉ dựa trên sơ đồ, vì các tài nguyên đó có thể phát sinh chi phí hoặc khác kiến trúc thực tế.

### 4.2. EC2, ENI và Security Group

| Thành phần | Instance type | Private IP | Instance ID |
| --- | --- | --- | --- |
| suricata-client | t3.micro | 10.20.1.10 | i-0add01289fbf74e8d |
| suricata-web | m5.large | 10.20.1.20 | i-05af0dde755548273 |
| suricata-sensor | t3.large | 10.20.2.20 | i-0818a0f51591b1f47 |

Client và Web dùng Amazon Linux 2023; Sensor dùng Ubuntu 24.04.5 LTS trong lần kiểm tra. Web ENI `eni-05e47aa0dd0617d33`, Sensor ENI `eni-029dc665bb49ac33c`. AMI ID, volume mapping và toàn bộ SG rule chưa đủ dữ liệu để điền chính xác vào template cuối; phải truy vấn lại trước khi tái tạo.

![EC2 instance review](../../evidence/week-03/infrastructure-review/screenshots/02-ec2-instance-review.png)

*Hình 4. Kiểm tra các instance và địa chỉ IP.*

| Yêu cầu kết nối | Cổng | Ý nghĩa |
| --- | --- | --- |
| Client → Web | TCP 80 | HTTP nội bộ |
| Web ENI → Sensor ENI | UDP 4789 | VXLAN Direct ENI |
| Health service | TCP 8081 | Health check; local và NLB ở phương án trước |
| Sensor → AWS endpoints | TCP 443 | API CloudWatch, S3, quản trị phù hợp môi trường |

Dùng `AWS::EC2::Instance`, và `AWS::EC2::NetworkInterface` nếu thiết kế cần khai báo ENI riêng. Security Group có thể dùng `AWS::EC2::SecurityGroup` và ingress/egress rule. Khi SG tham chiếu nhau, cần tránh dependency vòng; đối chiếu rule thực tế và chỉ cấp nguồn/đích cần thiết. Không mở SSH công khai hoặc UDP 4789 toàn Internet để thuận tiện triển khai.

![SG Direct ENI](../../evidence/week-03/packet-reordering/screenshots/08-sensor-direct-eni-security-group.png)

*Hình 5. Security Group được rà soát khi chuyển Direct ENI.*

### 4.3. IAM và quản trị

| Thành phần | Trạng thái đã biết |
| --- | --- |
| IAM role | LabRole |
| IAM instance profile | LabInstanceProfile |
| Quản trị EC2 | Session Manager |
| AWS CLI Windows | Phiên credentials tạm thời của Learner Lab |
| S3/CloudWatch từ Sensor | IAM instance profile, không cần nhúng access key trong script |

Khuyến nghị nhận tên instance profile có sẵn qua Parameter phù hợp, không tạo role/profile mới hoặc gán quyền vượt giới hạn Lab. Kiểm tra quyền CloudFormation và quyền underlying services; một API đọc thành công không chứng minh được phép tạo/xóa tài nguyên.

![IAM instance profile](../../evidence/week-03/s3-log-storage/screenshots/07-sensor-instance-profile-verification.png)

*Hình 6. Xác minh IAM instance profile trên Sensor.*

### 4.4. Traffic Mirroring

| Thành phần | Trạng thái hiện tại | Resource type đề xuất |
| --- | --- | --- |
| Source | ENI Web Server | Tham chiếu ENI |
| Filter | TCP 80 phù hợp hai chiều thử nghiệm | AWS::EC2::TrafficMirrorFilter |
| Filter rules | Chọn inbound/outbound HTTP theo cấu hình thực tế | AWS::EC2::TrafficMirrorFilterRule |
| Target | Direct ENI Sensor | AWS::EC2::TrafficMirrorTarget |
| Session | Liên kết source, filter và target | AWS::EC2::TrafficMirrorSession |
| NLB cũ | Đã triển khai/đánh giá, không phải đường mirror cuối | Chỉ đưa vào nếu phạm vi quản lý xác định rõ |

![Mirror session trước thay đổi](../../evidence/week-03/infrastructure-review/screenshots/04-traffic-mirror-session-review.png)

*Hình 7. Rà soát mirror session ban đầu.*

![Direct ENI target](../../evidence/week-03/packet-reordering/screenshots/09-direct-eni-mirror-target.png)

*Hình 8. Mirror target Direct ENI.*

![Mirror session sau thay đổi](../../evidence/week-03/packet-reordering/screenshots/11-mirror-session-after-switch.png)

*Hình 9. Xác minh cấu hình session sau chuyển đổi.*

Kết quả reordering baseline NLB 7/10 flow, Direct ENI 1/10 flow, mở rộng Direct ENI 0/30. Thiết kế mới cần phản ánh Direct ENI, nhưng không khẳng định phương án này luôn triệt tiêu reordering. CloudFormation không tự cải thiện chất lượng packet; vẫn cần E2E capture/detection.

### 4.5. CloudWatch và S3

| Tài nguyên | Giá trị đã kiểm chứng | Resource type đề xuất nếu được quản lý bởi stack |
| --- | --- | --- |
| CloudWatch Log Group | /aws/lab/suricata-ids/alerts | AWS::Logs::LogGroup |
| Retention | 60 ngày | RetentionInDays |
| Log Stream | suricata-sensor-i-0818a0f51591b1f47 | Tạo qua Agent hoặc khai báo rõ trách nhiệm |
| S3 bucket | suricata-evidence-24110349 | AWS::S3::Bucket |
| Bucket encryption | SSE-S3 AES256 | BucketEncryption |
| Versioning | Enabled | VersioningConfiguration |
| Public access block | Bật bốn tùy chọn tại lần kiểm tra | PublicAccessBlockConfiguration |
| Object Lock | Chưa xác minh | Không mặc định bật |

![CloudWatch và S3 review](../../evidence/week-03/infrastructure-review/screenshots/06-cloudwatch-s3-review.png)

*Hình 10. Rà soát hai đích lưu trữ trước tích hợp đầy đủ.*

![Versioning](../../evidence/week-03/s3-log-storage/screenshots/04a-s3-bucket-versioning.png)

*Hình 11. Xác minh S3 Versioning.*

![Public access block](../../evidence/week-03/s3-log-storage/screenshots/05-s3-bucket-public-access-block.png)

*Hình 12. Rà soát S3 Block Public Access.*

Bucket và Log Group đã chứa dữ liệu của dự án. Không tạo mới cùng tên trong stack với giả định tài nguyên sẽ được tự động nhận quản lý. Với hạ tầng hiện có, ưu tiên tham chiếu giá trị đã tạo hoặc lập kế hoạch import riêng theo mục 7.

## 5. Thiết kế CloudFormation template đề xuất

### 5.1. Phân tách Parameter, Resource và Output

| Nhóm | Đề xuất |
| --- | --- |
| Parameters | ProjectName, VpcCidr, AppSubnetCidr, MonitorSubnetCidr, AvailabilityZone |
| Parameters compute | ClientAmiId, WebAmiId, SensorAmiId, instance types, Private IP nếu cần |
| Parameters tích hợp | ExistingInstanceProfileName, EvidenceBucketName, AlertLogGroupName |
| Parameters mirror hiện có | WebEniId, SensorEniId, TrafficMirrorFilterId nếu tái sử dụng |
| Resources | Chỉ những tài nguyên được stack sở hữu rõ ràng |
| Outputs | VPC/subnet/instance/ENI/mirror session ID; log group, bucket name |
| Tags | Project, Name, Environment; quy ước nhất quán và không chứa secrets |

AMI ID và ENI ID phụ thuộc Region và lần triển khai; không dùng AMI của Region khác. Nếu dùng mode tạo mới và tái sử dụng trong cùng template, phải thiết kế Conditions và dependency rõ ràng; khuyến nghị bước đầu đơn giản hóa bằng một phạm vi quản lý nhỏ thay vì hỗ trợ mọi mode cùng lúc.

### 5.2. Quan hệ phụ thuộc

```mermaid
flowchart TD
    V["VPC"] --> AS["App subnet"]
    V --> MS["Monitor subnet"]
    V --> SG["Security Groups"]
    V --> RT["Route table / association"]
    AS --> C["Client EC2"]
    AS --> W["Web EC2 / ENI"]
    MS --> S["Sensor EC2 / ENI"]
    SG --> C
    SG --> W
    SG --> S
    F["Mirror filter"] --> FR["Filter rules"]
    S --> T["Direct ENI target"]
    W --> M["Mirror session"]
    FR --> M
    T --> M
    IW["Existing instance profile"] --> C
    IW --> W
    IW --> S
    CW["Log Group"] --> CFG["Sensor log configuration"]
    B["Evidence bucket"] --> CFG
    S --> CFG
```

**Hình 13.** Quan hệ logic giữa tài nguyên và cấu hình. Khi triển khai, sử dụng tham chiếu CloudFormation như Ref/GetAtt và phụ thuộc rõ ràng cho trường hợp không thể suy ra từ tham chiếu. Không coi sơ đồ này là dependency graph đã xuất từ stack.

### 5.3. Mẫu CloudFormation minh họa Direct ENI (chưa triển khai)

Đoạn YAML sau chỉ minh họa một **phạm vi tài nguyên nhỏ**: tạo target và session bằng ENI/filter đã tồn tại. Không thay thế toàn bộ `iac/template.yaml`. Không deploy lên môi trường đang vận hành nếu chưa rà soát session hiện tại; tạo session trùng hoặc thay đổi đích mirror có thể làm sai kết quả giám sát.

```yaml
AWSTemplateFormatVersion: '2010-09-09'
Description: Illustrative Suricata Direct ENI mirror resources only

Parameters:
  WebEniId:
    Type: String
    Description: Existing web source ENI
  SensorEniId:
    Type: String
    Description: Existing sensor destination ENI
  MirrorFilterId:
    Type: String
    Description: Existing validated traffic mirror filter
  SessionNumber:
    Type: Number
    Description: Reviewed unused session priority for the source ENI

Resources:
  SensorMirrorTarget:
    Type: AWS::EC2::TrafficMirrorTarget
    Properties:
      NetworkInterfaceId: !Ref SensorEniId
      Description: Direct ENI destination for IDS

  WebMirrorSession:
    Type: AWS::EC2::TrafficMirrorSession
    Properties:
      NetworkInterfaceId: !Ref WebEniId
      TrafficMirrorTargetId: !Ref SensorMirrorTarget
      TrafficMirrorFilterId: !Ref MirrorFilterId
      SessionNumber: !Ref SessionNumber

Outputs:
  MirrorTargetId:
    Value: !Ref SensorMirrorTarget
  MirrorSessionId:
    Value: !Ref WebMirrorSession
```

Ý nghĩa: source và filter là tham số ngoài stack; target/session trong ví dụ là tài nguyên mới do stack quản lý. Mẫu chưa khai báo SG, filter rules, VNI, packet length hay các cấu hình phụ thuộc khác vì phải lấy đúng từ hạ tầng thực tế. Đây không phải cấu hình final đã kiểm chứng, không có kết quả validate-template hoặc deploy.

### 5.4. Mẫu bổ sung chính sách bảo toàn dữ liệu (đề xuất)

Nếu một stack **được phép sở hữu** bucket hoặc log group qua tạo mới/import hợp lệ, có thể cân nhắc cấu hình giữ lại tài nguyên:

```yaml
Resources:
  AlertLogGroup:
    Type: AWS::Logs::LogGroup
    DeletionPolicy: Retain
    UpdateReplacePolicy: Retain
    Properties:
      LogGroupName: !Ref AlertLogGroupName
      RetentionInDays: 60
```

Đây là fragment minh họa, cần Parameter tương ứng. Retain giúp giữ tài nguyên trong các tình huống CloudFormation xóa hoặc thay thế theo chính sách, nhưng không bảo vệ khỏi mọi thao tác xóa trực tiếp bên ngoài stack, không bảo đảm miễn phí và không thay thế backup/retention. Không dùng fragment để tạo lại group đã tồn tại mà chưa xác định phương án tham chiếu hoặc import.

## 6. Quản lý cấu hình Sensor và tự động hóa

### 6.1. Ánh xạ cấu hình repository với runtime

| Repo | Nơi chạy / chức năng |
| --- | --- |
| sensor/cloudwatch-agent-config.json | /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json |
| sensor/runtime-directory.conf | Cấu hình runtime directory của Suricata, đối chiếu drop-in thực tế |
| sensor/suricata-health.service | Unit cho health service |
| sensor/health.py | Logic kiểm tra health |
| scripts/upload-alerts-to-s3.py | /opt/suricata/scripts/upload-alerts-to-s3.py |
| scripts/scheduled-s3-upload.py | /opt/suricata/scripts/scheduled-s3-upload.py |
| sensor/systemd/suricata-s3-upload.service | /etc/systemd/system/suricata-s3-upload.service |
| sensor/systemd/suricata-s3-upload.timer | /etc/systemd/system/suricata-s3-upload.timer |

Các file này hỗ trợ cấu hình tái lập và automation. Chưa xác minh một cơ chế bootstrap hoàn chỉnh bằng CloudFormation UserData hoặc SSM Automation có thể cài toàn bộ Sensor từ instance mới.

### 6.2. Thông số runtime đã kiểm chứng

| Thành phần | Giá trị |
| --- | --- |
| Suricata | 8.0.9, ens5, AF_PACKET_DEV |
| Health | /health trên TCP 8081 |
| EVE JSON | /var/log/suricata/eve.json |
| Agent | 1.300075.0b2061, cwagent |
| Agent filter | alert-only, force flush 5 giây |
| Python venv | /opt/suricata/s3-venv/bin/python |
| Boto3/Botocore | 1.45.7 / 1.45.7 |
| Window / grace | 300s / 120s |
| Max windows | 12 |
| Scheduler | systemd oneshot service |
| Timer | Mỗi 5 phút UTC, Persistent=true |
| Checkpoint | /var/lib/suricata-s3-upload/checkpoint.json |
| Pending | /var/lib/suricata-s3-upload/pending/ |

![Cấu hình Agent](../../evidence/week-03/cloudwatch-integration/screenshots/11-cloudwatch-agent-alert-configuration.png)

*Hình 14. Cấu hình log Agent đã triển khai.*

![S3 service Windows](../../evidence/week-03/s3-log-storage/screenshots/65-windows-s3-systemd-service-configuration.png)

*Hình 15. File service được quản lý trong repository; kiểm tra hash.*

![S3 timer Windows](../../evidence/week-03/s3-log-storage/screenshots/76-windows-s3-systemd-timer-configuration.png)

*Hình 16. File timer được quản lý dưới dạng cấu hình.*

### 6.3. Xác minh đồng bộ mã nguồn

| File | SHA-256 ghi nhận trong lần kiểm tra |
| --- | --- |
| upload-alerts-to-s3.py | 89d8b5929f4353d463d0b687063c7a6807b12a49bc0435d80518c8821a55f98c |
| scheduled-s3-upload.py | 397e2bc44a2b03fdaf9e69386c1afe56e0ac54e7b6b0e5c106dcb225f62b8a93 |
| suricata-s3-upload.service | 638bbdcffa49aa3eff809379cd43d5d2a75e678d81d7012fa4ec9dfe893e6336 |
| suricata-s3-upload.timer | 5fedabcbba5e755121f9814bc125699da83ea3ab1e787bc048ded36f9d17f468 |
| cloudwatch-agent-config.json | debff501081ed5bc9fd53cc004bad8479411d191934d0b3da5cc64bd661d3ef9 |

Đây là hash của phiên bản đã kiểm thử, không phải hash bắt buộc của mọi thay đổi. Khi sửa code hoặc line ending, cần kiểm tra lại.

```powershell
Get-FileHash .\scripts\upload-alerts-to-s3.py,
    .\scripts\scheduled-s3-upload.py,
    .\sensor\systemd\suricata-s3-upload.service,
    .\sensor\systemd\suricata-s3-upload.timer,
    .\sensor\cloudwatch-agent-config.json -Algorithm SHA256
```

```bash
sudo sha256sum /opt/suricata/scripts/upload-alerts-to-s3.py \
 /opt/suricata/scripts/scheduled-s3-upload.py \
 /etc/systemd/system/suricata-s3-upload.service \
 /etc/systemd/system/suricata-s3-upload.timer \
 /opt/aws/amazon-cloudwatch-agent/etc/suricata-alerts.json
```

### 6.4. Định hướng bootstrap từ IaC (chưa thực nghiệm)

Một instance Sensor mới cần được cấu hình phần mềm theo thứ tự kiểm soát:

1. Cài Suricata, ruleset và cấu hình capture interface phù hợp.
2. Cài health service, kiểm tra runtime directory và socket.
3. Cài CloudWatch Agent, ACL đọc log, cấu hình group/stream đúng.
4. Cài Python venv, dependency pin, scripts và unit.
5. Chỉ khởi tạo checkpoint nếu đúng là state mới; nếu thay instance phải xử lý log/state cũ qua quy trình phục hồi.
6. Dry-run trước khi enable timer; kiểm tra endpoint và IAM.
7. Thử traffic nội bộ, xác minh local/CW/S3, lưu evidence.

Không đặt access key, session token, secret trong UserData hoặc template. Không ghi đè checkpoint trong mỗi lần bootstrap hoặc reboot. Tài nguyên disk/EBS, state và log cần có quy trình lưu giữ độc lập khi thay instance.

![Timer sau reboot](../../evidence/week-03/s3-log-storage/screenshots/86-sensor-s3-post-reboot-automatic-execution.png)

*Hình 17. Bằng chứng automation tiếp tục sau reboot; không phải bằng chứng bootstrap từ CloudFormation.*

## 7. Phương án tiếp nhận hạ tầng hiện có

### 7.1. Ba lựa chọn và đánh đổi

| Phương án | Mô tả | Ưu điểm | Rủi ro |
| --- | --- | --- | --- |
| Reference | Template nhận ID/tên tài nguyên hiện có, không sở hữu chúng | Ít tác động đến lab đang chạy | Chưa tái tạo hoàn toàn hạ tầng |
| Import | Tiếp nhận tài nguyên đủ điều kiện vào CloudFormation stack | Quản lý vòng đời qua template | Phải xác định resource import hỗ trợ, quyền, đúng physical ID và cấu hình |
| Recreate | Triển khai stack riêng từ template đã kiểm tra | Kiểm chứng khả năng tái tạo tốt hơn | Tốn tài nguyên/chi phí, xung đột tên và CIDR, không giữ state cũ tự động |

**Khuyến nghị cho lab hiện tại:** trước tiên inventory và tham chiếu phần tài nguyên đã tồn tại; nếu được phép thực hiện IaC, lập kế hoạch import hoặc triển khai môi trường thử riêng cho phạm vi nhỏ, không tự tạo đè bucket/Log Group hay session đang sử dụng. Import phải kiểm tra hỗ trợ của từng loại tài nguyên và điều kiện dịch vụ, không giả định mọi loại đều hỗ trợ. Sau import cần kiểm tra drift/cấu hình; khả năng drift detection cũng tùy resource type.

### 7.2. Kiểm tra stack hiện có (chỉ đọc)

Trên PowerShell, khi credential Lab hợp lệ:

```powershell
aws sts get-caller-identity --profile default
aws cloudformation describe-stacks --region us-east-1 --no-cli-pager
```

Nếu tài khoản có stack liên quan dự án, đọc theo đúng tên đã tìm được:

```powershell
$StackName = Read-Host "Enter verified existing stack name"
aws cloudformation describe-stacks --stack-name $StackName --region us-east-1 --no-cli-pager
aws cloudformation list-stack-resources --stack-name $StackName --region us-east-1 --no-cli-pager
```

So khớp PhysicalResourceId với VPC, EC2, ENI, log group và bucket thực tế; không suy ra tên stack chỉ từ tên project. Nếu AccessDenied, ghi nhận quyền giới hạn, không tìm cách vượt quyền Lab. Không có bằng chứng trong tài liệu hiện tại cho thấy các lệnh này đã chạy.

## 8. Quy trình kiểm tra và triển khai IaC

### 8.1. Giai đoạn A – Inventory thực tế (chỉ đọc)

Các lệnh dưới đây là hướng dẫn bổ sung để hoàn thiện template; một số tài nguyên đã được rà soát qua AWS CLI ở Week 3, nhưng không coi cả khối lệnh này đã chạy đầy đủ.

```powershell
aws sts get-caller-identity --profile default
aws ec2 describe-vpcs --region us-east-1 --filters "Name=tag:Name,Values=suricata-vpc" --no-cli-pager
aws ec2 describe-subnets --region us-east-1 --filters "Name=vpc-id,Values=vpc-015d40afe52f4cb24" --no-cli-pager
aws ec2 describe-route-tables --region us-east-1 --filters "Name=vpc-id,Values=vpc-015d40afe52f4cb24" --no-cli-pager
aws ec2 describe-security-groups --region us-east-1 --filters "Name=vpc-id,Values=vpc-015d40afe52f4cb24" --no-cli-pager
aws ec2 describe-instances --region us-east-1 --filters "Name=tag:Name,Values=suricata-client,suricata-web,suricata-sensor" --no-cli-pager
aws ec2 describe-traffic-mirror-sessions --region us-east-1 --no-cli-pager
aws ec2 describe-traffic-mirror-targets --region us-east-1 --no-cli-pager
aws ec2 describe-traffic-mirror-filters --region us-east-1 --no-cli-pager
aws logs describe-log-groups --region us-east-1 --log-group-name-prefix "/aws/lab/suricata-ids/alerts" --no-cli-pager
aws s3api get-bucket-versioning --bucket suricata-evidence-24110349 --region us-east-1
aws s3api get-bucket-encryption --bucket suricata-evidence-24110349 --region us-east-1
aws s3api get-public-access-block --bucket suricata-evidence-24110349 --region us-east-1
```

Các ID chỉ hợp lệ trong lab đã ghi nhận; khi triển khai lại cập nhật ID trước. Rà soát output có thông tin nhạy cảm trước khi lưu vào repository. Không lưu credential, nội dung object hoặc toàn bộ PCAP chỉ để chứng minh inventory.

### 8.2. Giai đoạn B – Kiểm tra template và cú pháp

```powershell
if (!(Test-Path .\iac\template.yaml)) { throw "Template missing" }
if ((Get-Item .\iac\template.yaml).Length -eq 0) { throw "Template is empty" }
aws cloudformation validate-template --region us-east-1 --template-body file://iac/template.yaml --no-cli-pager
if ($LASTEXITCODE -ne 0) { throw "Template validation failed" }
```

Nếu validate thành công, đó là bước kiểm tra template, chưa phải kết quả tạo stack. Có thể bổ sung cfn-lint nếu môi trường cho phép; lint/schema checks không thay thế kiểm tra quyền, quota, AMI, dependency, đối chiếu thông số thực tế và smoke test.

Checklist review:

- [ ] YAML hợp lệ và có Resources khai báo rõ.
- [ ] Không có access key, token, secret hoặc AMI/ID lỗi thời.
- [ ] Cấu hình Direct ENI phù hợp phương án cuối.
- [ ] VPC, subnet, routes, SG đúng inventory.
- [ ] Có phương án cho bucket và log group hiện có, không tạo trùng tên.
- [ ] Quyền IAM tận dụng LabInstanceProfile hợp lệ.
- [ ] Tách state runtime khỏi mã cấu hình.
- [ ] Có kế hoạch bảo toàn log/checkpoint và chi phí trong Learner Lab.

### 8.3. Giai đoạn C – Review change set (đề xuất, chưa thực hiện)

1. Chọn phương án CREATE cho stack mới độc lập, UPDATE nếu stack đang quản lý tài nguyên, hoặc import theo quy trình phù hợp.
2. Trên CloudFormation Console, chọn đúng template và Parameters đã rà soát.
3. Tạo change set để xem tác động dự kiến; không execute khi chưa review.
4. Đối chiếu Resource Action, logical ID, physical resource, Replacement và dependency.
5. Dừng nếu có xóa/thay thế bucket chứa evidence, Log Group, Sensor hoặc mirror session đang vận hành ngoài phạm vi được đồng ý.
6. Kiểm tra hạn mức instance, Region, chi phí và quyền Learner Lab.
7. Chỉ thực thi sau khi phạm vi và tác động đã được người phụ trách chấp nhận.

CloudFormation change set hỗ trợ review trước khi áp dụng, nhưng không bảo đảm thao tác sẽ thành công. Không cung cấp lệnh deploy tự động cho template chưa được xem. Việc tạo hoặc thực thi stack mới có thể phát sinh chi phí; không thực hiện chỉ để có ảnh báo cáo.

Nếu change set đã được tạo đúng phạm vi, có thể đọc lại:

```powershell
$StackName = Read-Host "Stack name"
$ChangeSetName = Read-Host "Change set name"
aws cloudformation describe-change-set --stack-name $StackName --change-set-name $ChangeSetName --region us-east-1 --no-cli-pager
```

### 8.4. Giai đoạn D – Kiểm thử sau triển khai được phép

```powershell
$StackName = Read-Host "Verified stack name"
aws cloudformation describe-stacks --stack-name $StackName --region us-east-1 --no-cli-pager
aws cloudformation list-stack-resources --stack-name $StackName --region us-east-1 --no-cli-pager
aws cloudformation describe-stack-events --stack-name $StackName --region us-east-1 --max-items 30 --no-cli-pager
```

Chỉ thực hiện sau khi có stack thật. Stack CREATE_COMPLETE/UPDATE_COMPLETE cần đối chiếu Resources và Outputs, không dừng đánh giá ở status. Kiểm tra runtime trên Sensor:

```bash
date -u; hostname
systemctl is-active suricata.service suricata-health.service amazon-cloudwatch-agent.service
systemctl is-enabled suricata-s3-upload.timer
systemctl list-timers --all suricata-s3-upload.timer --no-pager
curl -i --max-time 5 http://127.0.0.1:8081/health
sudo /opt/suricata/s3-venv/bin/python \
 /opt/suricata/scripts/scheduled-s3-upload.py --dry-run --max-windows 12
```

Khi xác minh automation phải để timer tự kích hoạt đúng lịch; chạy uploader thủ công không chứng minh timer hoạt động. Lặp lại kiểm thử Client/Web, VXLAN, alert local, CloudWatch, S3 và integrity. Nếu deploy mới, điều chỉnh IP, stream template, bucket và sensor ID trong script/cấu hình. Không tái sử dụng checkpoint của sensor khác một cách tùy tiện.

### 8.5. Quy trình quản lý thay đổi tổng hợp

```mermaid
flowchart LR
    A["Inventory / source control"] --> B["Review template"]
    B --> C["Validate / lint"]
    C --> D["Review change set"]
    D --> E{"Phạm vi an toàn và được phép?"}
    E -->|Không| F["Dừng và chỉnh thiết kế"]
    F --> B
    E -->|Có| G["Triển khai được duyệt"]
    G --> H["Kiểm tra resources và events"]
    H --> I["E2E, reboot và data integrity"]
    I --> J["Lưu evidence và commit"]
```

## 9. Bảo mật, quản lý thay đổi và phục hồi

### 9.1. Kiểm soát mã nguồn

- Không commit credentials, file .env, private key, token hoặc PCAP thô.
- Dùng Parameters và instance profile, không hard-code bí mật vào template, scripts hay UserData.
- Chỉ lưu thông tin tài nguyên/ảnh chụp cần thiết; che dữ liệu nhạy cảm khi công bố.
- Chuẩn hóa LF/UTF-8 khi file cần đồng nhất byte trên Linux; kiểm tra hash.
- Kiểm tra staged diff trước khi commit; không dùng git add . một cách không chọn lọc.

Ví dụ quy trình Git **sau khi** template đã được xác minh và tài liệu sẵn sàng:

```powershell
git status --short
git diff -- iac/template.yaml docs/week-03/infrastructure-as-code.md
git add -- docs/week-03/infrastructure-as-code.md
git diff --cached --stat
git diff --cached
# Chỉ commit khi nội dung staged đã được review:
# git commit -m "docs(week3): document IaC scope and validation workflow"
```

Không mặc định stage template chưa đọc hoặc commit file không liên quan. Lệnh commit được để comment vì tài liệu này không thực hiện thao tác Git trên máy người dùng.

### 9.2. Bảo toàn dữ liệu và rollback

| Rủi ro | Biện pháp đề xuất |
| --- | --- |
| Thay Sensor hoặc EBS | Bảo toàn log/checkpoint/snapshot và kiểm tra khả năng khôi phục trước |
| Tạo mirror session trùng | Đối chiếu source/target/filter, session priority và phạm vi |
| Bucket/Log Group bị xóa/thay thế | Reference hoặc import có kiểm soát; Retain nếu stack quản lý và chính sách phù hợp |
| Quyền IAM bị từ chối | Dừng thao tác, điều tra role và giới hạn Lab |
| AWS credentials hết hạn giữa quy trình | Làm mới phiên hợp lệ, đối chiếu trạng thái stack trước retry |
| Rollback stack | Đọc stack events; không xem rollback là phục hồi dữ liệu ứng dụng tự động |
| Drift do sửa console | Ghi nhận thay đổi, kiểm tra drift với resource hỗ trợ, cập nhật template sau review |
| Chi phí do tài nguyên dư | Rà soát inventory và tài nguyên được stack sở hữu; không xóa dữ liệu evidence tùy tiện |

Khi nâng cấp cấu hình Sensor, dùng quy trình bảo trì đã nêu trong [Troubleshooting](troubleshooting.md): ngừng lịch timer có kiểm soát khi cần, chờ batch hoàn thành, bảo toàn state, kiểm tra syntax/hash, dry-run và bật lại. Không reset checkpoint chỉ để làm sạch backlog. Rollback template và rollback trạng thái ứng dụng là hai việc khác nhau.

### 9.3. Phạm vi của retention và bảo mật

S3 Versioning, SSE-S3 và Block Public Access đã được xác minh. Kiểm tra Version ID và SHA-256 hỗ trợ xác minh object, nhưng không đồng nghĩa S3 immutable. Object Lock chưa xác minh do quyền Lab. Retain là đề xuất cho tài nguyên được stack quản lý; không tuyên bố đang được áp dụng nếu chưa xem template.

## 10. Tiêu chí nghiệm thu và minh chứng

### 10.1. Kết quả đã có

| Hạng mục | Kết quả | Nhóm evidence |
| --- | --- | --- |
| Inventory VPC/EC2 | Đã rà soát | infrastructure-review |
| Chuyển Direct ENI | Đã kiểm thử | packet-reordering |
| Suricata autostart/socket | Đã kiểm thử reboot | sensor-reboot-validation |
| CloudWatch Agent / ACL / log | Đã kiểm chứng | cloudwatch-integration |
| S3 automation / timer / checkpoint | Đã kiểm chứng | s3-log-storage |
| E2E sau reboot và three-way | Đã kiểm chứng | s3-log-storage |
| Hash script/unit | Đã đối chiếu | s3-log-storage |

![Three-way E2E](../../evidence/week-03/s3-log-storage/screenshots/96-sensor-s3-e2e-three-way-verification.png)

*Hình 18. Kết quả kiểm thử cuối của hạ tầng hiện tại: Sensor, CloudWatch và S3 khớp cả bốn alert; không phải phép thử trên stack IaC mới.*

### 10.2. Checklist nghiệm thu riêng CloudFormation

| Tiêu chí | Trạng thái hiện tại |
| --- | --- |
| Có đường dẫn iac/template.yaml trong Git status | Đã ghi nhận |
| Đọc nội dung template, mapping resource/parameter | Chưa xác minh |
| Template được track và commit | Chưa xác minh |
| validate-template PASS | Chưa có evidence |
| cfn-lint PASS, nếu dùng | Chưa có evidence |
| Stack đã được xác định hoặc tạo/import hợp lệ | Chưa có evidence |
| Change set được review / thao tác được phép | Chưa có evidence |
| Stack status và physical resources khớp | Chưa có evidence |
| Kiểm thử từ một môi trường do IaC tạo | Chưa xác minh |
| Phục hồi và bảo toàn dữ liệu khi update/replace | Chưa kiểm thử đầy đủ |

Không dùng ảnh systemd timer hoặc bucket console để đánh dấu validation/cloudformation deploy PASS.

### 10.3. Danh sách ảnh IaC đề xuất cần bổ sung

Sau khi kiểm tra nội dung template và được phép thực hiện các bước phù hợp, lưu ảnh mới trong thư mục đề xuất:

```text
evidence/week-03/infrastructure-as-code/screenshots/
```

| Tên file đề xuất | Nội dung cần chụp | Trạng thái |
| --- | --- | --- |
| 01-iac-template-inventory.png | Get-ChildItem, file size và Git status | Chưa thu |
| 02-iac-template-parameters-resources.png | Template thực tế và phạm vi quản lý | Chưa thu |
| 03-iac-template-validation.png | validate-template output/exit code | Chưa thu |
| 04-iac-stack-inventory.png | Stack hiện có hoặc ghi nhận không có stack | Chưa thu |
| 05-iac-change-set-review.png | Resource action / Replacement, nếu được phép | Chưa thu |
| 06-iac-stack-status.png | Stack status và event, nếu triển khai được | Chưa thu |
| 07-iac-stack-resource-verification.png | Logical/physical ID và Outputs | Chưa thu |
| 08-iac-post-deployment-e2e.png | Capture, alert/CW/S3 và health trên hạ tầng do IaC quản lý | Chưa thu |

Các tên trên là kế hoạch evidence, không phải file đã tồn tại; vì vậy không chèn đường dẫn ảnh giả định. Nếu chỉ được phép validate template trong Lab, báo cáo chính xác phạm vi đó mà không bắt buộc tạo stack để đủ danh sách ảnh.

## 11. Đánh giá, hạn chế và hướng phát triển

### 11.1. Kết quả và giá trị của cấu hình dạng code

Hệ thống đã có các thành phần vận hành được quản lý bằng file cấu hình và script: CloudWatch Agent, health service, Suricata runtime directory, S3 uploader/scheduler và systemd timer. Các lần chạy thực tế chứng minh khả năng xử lý backlog, giữ checkpoint qua reboot, conditional write, kiểm tra SHA-256 và lưu đầy đủ alert E2E.

Lớp CloudFormation là bước tiếp theo để quản lý vòng đời AWS resource có thể tái lập. Không đánh đồng việc đã có file template với việc IaC đã hoàn thành.

### 11.2. Hạn chế

- Chưa đọc được nội dung template thực tế nên chưa thể đánh giá completeness, syntax, dependency và quyền triển khai.
- Learner Lab giới hạn Region, tài nguyên, phiên IAM và budget; một số thao tác import/create/update có thể không được phép.
- Hệ thống một AZ, một Sensor; template không tự tạo high availability nếu không thiết kế thêm.
- Chưa kiểm thử tái triển khai toàn bộ từ đầu hoặc bootstrap nguyên Sensor bằng UserData/SSM.
- Chưa có quy trình migration log/checkpoint giữa hai Sensor khi resource bị thay thế.
- Chưa có pipeline CI/CD cho validation, drift detection hoặc CloudFormation deployment được xác minh.
- Log rotation, late events, Object Lock và lifecycle dài hạn vẫn cần đánh giá riêng.

### 11.3. Lộ trình đề xuất

| Thứ tự | Công việc | Tiêu chí hoàn thành |
| --- | --- | --- |
| 1 | Rà soát template hiện có | Có nội dung, hash, Git diff, danh sách Resource |
| 2 | Đối chiếu inventory và phạm vi quản lý | Không trùng bucket/group/session ngoài ý muốn |
| 3 | Chuẩn hóa parameter và dependency | Direct ENI, IAM Lab, log destination chính xác |
| 4 | Validation/lint | Có output thực và evidence |
| 5 | Kiểm tra stack và quyết định reference/import/recreate | Phương án được duyệt |
| 6 | Review change set / triển khai nếu được phép | Stack events và resources khớp |
| 7 | E2E trên hạ tầng quản lý IaC | Health, capture, alert, CW, S3, integrity |
| 8 | Cập nhật README/report | Trạng thái IaC phản ánh đúng các bước đã thực hiện |

## 12. Kết luận và tài liệu tham khảo

Week 3 đã xác minh hoạt động thực tế của kiến trúc Direct ENI, Suricata, CloudWatch Logs và S3 automation. Việc lưu giữ script, cấu hình, systemd unit, hash và evidence là nền tảng tốt cho quản lý cấu hình có phiên bản.

Đối với Infrastructure as Code, dự án có thư mục iac và đường dẫn template.yaml đã ghi nhận trong Git status, nhưng phần validation, stack lifecycle và kiểm thử tái triển khai chưa có minh chứng. Tài liệu này hoàn thiện thiết kế, hướng quản lý hạ tầng và tiêu chí nghiệm thu; cần bổ sung kết quả thật trước khi đánh dấu hạng mục CloudFormation deployment hoàn thành.

### Tài liệu nội bộ

- [Architecture](architecture.md)
- [Packet Reordering](packet-reordering.md)
- [Sensor Reboot Validation](sensor-reboot-validation.md)
- [CloudWatch Integration](cloudwatch-integration.md)
- [CloudWatch Logs](cloudwatch-logs.md)
- [S3 Log Storage](s3-log-storage.md)
- [Troubleshooting](troubleshooting.md)
- [Template trong repository](../../iac/template.yaml)

### Tài liệu AWS chính thức (tham khảo ngày 24/12/2026)

1. [AWS CLI – validate-template](https://docs.aws.amazon.com/cli/latest/reference/cloudformation/validate-template.html).
2. [AWS CloudFormation – Update stacks using change sets](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-changesets.html).
3. [AWS CloudFormation – Import resources](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/import-resources-automatically.html).
4. [AWS CloudFormation – TrafficMirrorTarget](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ec2-trafficmirrortarget.html).
5. [AWS CloudFormation – TrafficMirrorSession](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ec2-trafficmirrorsession.html).
6. [AWS CloudFormation – DeletionPolicy](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-attribute-deletionpolicy.html).

Ảnh minh chứng được tham chiếu từ các thư mục evidence đã cung cấp, theo đường dẫn tương đối đến file này. Không có ảnh CloudFormation mới được tạo hoặc thao tác AWS mới được thực hiện khi lập tài liệu.
