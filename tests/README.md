# IDS Testing

## 1. Purpose

Verify that Suricata can inspect mirrored HTTP traffic and generate alerts using the ET Open ruleset.

## 2. Test Environment

| Instance | Private IP | Role |
|---|---|---|
| suricata-client | 10.20.1.10 | Generate HTTP traffic |
| suricata-web | 10.20.1.20 | Nginx Web Server |
| suricata-sensor | 10.20.2.20 | Traffic inspection and alert detection |

## 3. Test Files

| File | Purpose |
|---|---|
| normal.txt | Generate normal HTTP traffic |
| positive.txt | Simulate signature-triggering content |
| http_test.py | Execute Negative and Positive Tests |

## 4. Prepare the Web Server

Run on suricata-web:

```bash
printf 'service healthy\n' | sudo tee /usr/share/nginx/html/normal.txt
printf 'uid=0(root)\n' | sudo tee /usr/share/nginx/html/positive.txt
```

## 5. Negative Test

Run on suricata-client:

```bash
curl -i http://10.20.1.20/normal.txt
```

Expected result:

- HTTP 200 OK.
- Response: service healthy.
- No alert matching SID 2100498 for this flow.

## 6. Positive Test

Copy http_test.py to suricata-client and run:

```bash
python3 http_test.py
```

The script performs both Negative Test and Positive Test.

Expected result:

- HTTP 200 OK.
- Response: uid=0(root).
- Suricata generates an alert matching SID 2100498.

The test content is simulated and does not perform an actual exploit.

## 7. Verify Alerts

Run on suricata-sensor:

```bash
sudo jq -c 'select(.event_type == "alert" and .alert.signature_id == 2100498)' /var/log/suricata/eve.json
```

```bash
sudo grep -F '[1:2100498:7]' /var/log/suricata/fast.log
```

## 8. Expected Signature

- Signature ID: 2100498
- Signature: GPL ATTACK_RESPONSE id check returned root
- Protocol: TCP/HTTP
- Action: allowed

## 9. Known Limitation

Mirrored TCP packets may arrive out of order when using an NLB as the Traffic Mirror Target.

The Python test introduces delays between connection establishment, HTTP data transfer, and connection termination to reduce packet-ordering issues during controlled testing.

This does not eliminate packet reordering in production traffic.

## 10. Evidence

See:

../evidence/week-02/mirroring-alert-test/
