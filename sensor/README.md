# Suricata Sensor

## 1. Environment

| Component | Configuration |
|---|---|
| Instance | suricata-sensor |
| Private IP | 10.20.2.20 |
| Instance Type | t3.large |
| Operating System | Ubuntu 24.04 LTS |
| Suricata Version | 8.0.9 |
| Capture Mode | AF_PACKET |
| Network Interface | ens5 |
| Ruleset | ET Open |
| VXLAN Port | UDP 4789 |
| Health Check Port | TCP 8081 |

## 2. Configuration Files

| File | Description |
|---|---|
| health.py | HTTP health check server |
| suricata-health.service | Systemd health check service |
| suricata-network-config.txt | Network configuration reference |
| runtime-directory.conf | Runtime socket directory fix |

## 3. Suricata Configuration

The main configuration file is:

/etc/suricata/suricata.yaml

Main settings:

- HOME_NET: 10.20.1.20/32
- EXTERNAL_NET: !$HOME_NET
- AF_PACKET interface: ens5
- BPF filter: udp dst port 4789
- VXLAN decoder: enabled
- VXLAN port: 4789

See suricata-network-config.txt for additional configuration details.

This reference file is not a complete replacement for suricata.yaml.

## 4. Update Ruleset

```bash
sudo suricata-update
```

Validate the configuration:

```bash
sudo suricata -T -c /etc/suricata/suricata.yaml
```

## 5. Deploy Health Check Service

Prerequisites:

- Suricata is installed and configured.
- Python 3 is installed.
- The configuration files in this directory have been copied to the Sensor.

Run from the directory containing health.py and the service file:

```bash
sudo mkdir -p /opt/suricata-health
sudo install -m 0644 health.py /opt/suricata-health/health.py
sudo install -m 0644 suricata-health.service /etc/systemd/system/suricata-health.service
sudo systemctl daemon-reload
sudo systemctl enable --now suricata-health
```

Verify:

```bash
curl -i http://127.0.0.1:8081/health
```

Expected status:

- HTTP 200 when Suricata is active.
- HTTP 503 when Suricata is inactive.

The endpoint checks the Suricata service state, not complete detection readiness.

## 6. Runtime Socket Fix

Create the systemd drop-in directory:

```bash
sudo mkdir -p /etc/systemd/system/suricata.service.d
```

Install the configuration:

```bash
sudo install -m 0644 runtime-directory.conf /etc/systemd/system/suricata.service.d/runtime-directory.conf

sudo systemctl daemon-reload
sudo systemctl restart suricata
```

Wait until the Suricata engine has started, then verify:

```bash
sudo ls -lh /run/suricata/
sudo suricatasc -c ruleset-stats
```

## 7. Verify Sensor Operation

```bash
sudo systemctl status suricata --no-pager
sudo suricatasc -c iface-list
sudo suricatasc -c capture-mode
sudo suricatasc -c ruleset-stats
```

## 8. Log Files

| File | Purpose |
|---|---|
| /var/log/suricata/eve.json | Structured JSON events |
| /var/log/suricata/fast.log | Text-based alerts |
| /var/log/suricata/stats.log | Performance statistics |
| /var/log/suricata/suricata.log | Service and engine logs |

## 9. Week 2 Results

- Rules loaded: 53766
- Rules failed: 0
- Rules skipped: 0
- VXLAN decoding: Passed
- Signature detection: Passed
- Health check: HTTP 200 OK
- Unix command socket: Operational

## 10. Evidence

See:

../evidence/week-02/suricata-setup/
