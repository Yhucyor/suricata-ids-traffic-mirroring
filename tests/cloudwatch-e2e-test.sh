#!/bin/bash

# CloudWatch End-to-End Test
# Project: Suricata IDS with VPC Traffic Mirroring
# Student: Nguyen Trong Thuc - 24110349
# Run on EC2 Client only

WEB_IP="10.20.1.20"
RUN=$(date -u +%Y%m%dT%H%M%SZ)
PHASE=${1:-e2e}
TAG="week3-cw-$PHASE"

echo "======================================"
echo "Suricata CloudWatch End-to-End Test"
echo "======================================"

date -u
hostname

echo "Test Run ID: $RUN"
echo "Test Phase: $PHASE"
echo "Web Server: $WEB_IP"

# Negative Test
printf "\nNegative Test\n"

curl -sS --max-time 10 \
    -w '\nHTTP: %{http_code} | Source port: %{local_port}\n' \
    "http://$WEB_IP/normal.txt?$TAG=$RUN-negative"

# Positive Tests
for i in 1 2 3; do
    printf "\nPositive Test %02d\n" "$i"

    curl -sS --max-time 10 \
        -w '\nHTTP: %{http_code} | Source port: %{local_port}\n' \
        "http://$WEB_IP/positive.txt?$TAG=$RUN-positive-$i"

    sleep 2
done

echo
echo "======================================"
echo "Test traffic generation completed"

date -u
echo "Test Run ID: $RUN"

echo "======================================"