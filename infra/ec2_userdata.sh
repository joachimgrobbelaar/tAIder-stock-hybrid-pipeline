#!/bin/bash
set -euxo pipefail

dnf update -y
dnf install -y python3 python3-pip nginx tar gzip

mkdir -p /opt/traida
cd /opt/traida
aws s3 cp s3://taider-stock-data-965010002324-af-south-1/releases/traida-app.tar.gz /tmp/traida-app.tar.gz --region af-south-1
tar -xzf /tmp/traida-app.tar.gz -C /opt/traida

python3 -m venv /opt/traida/venv
/opt/traida/venv/bin/pip install --upgrade pip
/opt/traida/venv/bin/pip install flask gunicorn boto3 feedparser requests

cat <<'EOF' > /etc/systemd/system/traida.service
[Unit]
Description=trAIda.io Hybrid Stock Intelligence Dashboard
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/traida
Environment="TAIDER_AWS_REGION=af-south-1"
Environment="TRAIDA_COGNITO_POOL_ID=af-south-1_Ekdyx4z5p"
Environment="TRAIDA_COGNITO_CLIENT_ID=irpb4b7ha2jpv069bntk6gc11"
Environment="TRAIDA_COGNITO_DOMAIN=https://traida-auth-965010002324.auth.af-south-1.amazoncognito.com"
Environment="TRAIDA_SESSION_SECRET=$(openssl rand -hex 32)"
ExecStart=/opt/traida/venv/bin/gunicorn --workers 2 --bind 127.0.0.1:5000 --timeout 60 app:app
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat <<'EOF' > /etc/nginx/conf.d/traida.conf
server {
    listen 80 default_server;
    server_name _;
    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
EOF

rm -f /etc/nginx/conf.d/default.conf || true
sed -i 's/listen\s*80;/listen 8081;/g; s/listen\s*\[::\]:80;/listen [::]:8081;/g' /etc/nginx/nginx.conf || true

systemctl daemon-reload
systemctl enable --now traida.service
systemctl enable --now nginx
