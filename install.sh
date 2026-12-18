#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# SiteBuilder — One-Line Linux Installer (3x-ui style)
# Repository: https://github.com/mohammadimr6156/SiteBuilder
# Author: Mohammadrasoul Mohammadi (mohammadimr6156)
# ==============================================================================

REPO_URL="https://github.com/mohammadimr6156/SiteBuilder.git"
INSTALL_DIR="/opt/SiteBuilder"
SERVICE_NAME="sitebuilder"
CLI_BIN="/usr/local/bin/sitebuilder"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

info()  { echo -e "${CYAN}[INFO]${NC} $*"; }
ok()    { echo -e "${GREEN}[OK]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
error() { echo -e "${RED}[ERR]${NC} $*"; exit 1; }

[[ $EUID -eq 0 ]] || error "Please run this installer as root (use: sudo bash ...)."

command -v apt-get >/dev/null 2>&1 || error "This installer currently supports Ubuntu/Debian (apt-get)."

clear || true
echo -e "${CYAN}${BOLD}"
echo "======================================================"
echo "           SiteBuilder — Digital Shop Installer       "
echo "    https://github.com/mohammadimr6156/SiteBuilder    "
echo "======================================================"
echo -e "${NC}"

info "Installing system packages (python3, venv, git, curl, sqlite3)..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip git curl sqlite3 openssl >/dev/null
ok "System packages ready."

if [[ -d "${INSTALL_DIR}/.git" ]]; then
  info "Existing installation detected at ${INSTALL_DIR}. Updating..."
  git -C "${INSTALL_DIR}" fetch --all -q
  git -C "${INSTALL_DIR}" reset --hard origin/main -q
else
  info "Cloning SiteBuilder into ${INSTALL_DIR}..."
  rm -rf "${INSTALL_DIR}"
  git clone --depth 1 -q "${REPO_URL}" "${INSTALL_DIR}"
fi
ok "Source code downloaded."

info "Creating Python virtual environment and installing dependencies..."
python3 -m venv "${INSTALL_DIR}/.venv"
"${INSTALL_DIR}/.venv/bin/pip" install --upgrade pip -q
"${INSTALL_DIR}/.venv/bin/pip" install -r "${INSTALL_DIR}/requirements.txt" -q
ok "Python dependencies installed."

# Interactive configuration (read from /dev/tty when piped via bash <(curl ...))
TTY="/dev/tty"
ask() {
  local prompt="$1" default="$2" var
  if [[ -r "${TTY}" ]]; then
    read -r -p "$(echo -e "${BOLD}${prompt}${NC} [${default}]: ")" var < "${TTY}" || var=""
  else
    var=""
  fi
  echo "${var:-$default}"
}
ask_secret() {
  local prompt="$1" var
  if [[ -r "${TTY}" ]]; then
    read -r -s -p "$(echo -e "${BOLD}${prompt}${NC}: ")" var < "${TTY}" || var=""
    echo "" > "${TTY}"
  else
    var=""
  fi
  echo "${var}"
}

SERVER_IP="$(curl -4 -fsS --max-time 4 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')"
ENV_FILE="${INSTALL_DIR}/.env"

if [[ -f "${ENV_FILE}" ]]; then
  warn "Existing .env found — keeping your current secrets and settings."
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  APP_PORT="${APP_PORT:-8000}"
  APP_URL="${APP_URL:-http://${SERVER_IP}:${APP_PORT}}"
  SETUP_DOMAIN="n"
else
  echo ""
  APP_PORT="$(ask "App listening port" "8000")"
  ADMIN_NAME="$(ask "Admin display name" "مدیر فروشگاه")"
  ADMIN_ID="$(ask "Admin phone (09...) or email" "admin@example.com")"
  ADMIN_PASS="$(ask_secret "Admin password (leave empty to auto-generate)")"
  if [[ -z "${ADMIN_PASS}" ]]; then
    ADMIN_PASS="$(openssl rand -base64 12 | tr -dc 'A-Za-z0-9' | head -c 12)"
    GENERATED_PASS="1"
  else
    GENERATED_PASS="0"
  fi
  SEED_CHOICE="$(ask "Install sample Persian demo products? (y/n)" "y")"
  if [[ "${SEED_CHOICE,,}" == "y"* ]]; then SEED_DEMO="true"; else SEED_DEMO="false"; fi

  SETUP_DOMAIN="$(ask "Configure a domain with Nginx + free SSL (Let's Encrypt)? (y/n)" "n")"
  DOMAIN=""
  SSL_EMAIL=""
  COOKIE_SECURE="false"
  APP_URL="http://${SERVER_IP}:${APP_PORT}"
  if [[ "${SETUP_DOMAIN,,}" == "y"* ]]; then
    DOMAIN="$(ask "Enter your domain (e.g. shop.example.com)" "")"
    SSL_EMAIL="$(ask "Email for Let's Encrypt SSL notice" "${ADMIN_ID}")"
    if [[ -n "${DOMAIN}" ]]; then
      APP_URL="https://${DOMAIN}"
      COOKIE_SECURE="true"
    fi
  fi

  SECRET_KEY="$(openssl rand -hex 32)"
  WEBHOOK_SECRET="$(openssl rand -hex 20)"

  cat > "${ENV_FILE}" <<EOF
APP_HOST=127.0.0.1
APP_PORT=${APP_PORT}
APP_ENV=production
APP_URL=${APP_URL}
SECRET_KEY=${SECRET_KEY}
WEBHOOK_SECRET=${WEBHOOK_SECRET}
DATABASE_URL=sqlite:///${INSTALL_DIR}/data/sitebuilder.db
ADMIN_NAME=${ADMIN_NAME}
ADMIN_IDENTIFIER=${ADMIN_ID}
ADMIN_PASSWORD=${ADMIN_PASS}
SEED_DEMO_DATA=${SEED_DEMO}
MAX_IMAGE_MB=5
MAX_FILE_MB=200
COOKIE_SECURE=${COOKIE_SECURE}
EOF

  # If not using Nginx, listen on 0.0.0.0 so IP:PORT is directly reachable
  if [[ -z "${DOMAIN}" ]]; then
    sed -i 's/^APP_HOST=.*/APP_HOST=0.0.0.0/' "${ENV_FILE}"
  fi
  chmod 600 "${ENV_FILE}"
  ok "Configuration written to ${ENV_FILE}."
fi

# Install systemd service
info "Configuring systemd service (${SERVICE_NAME})..."
cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=SiteBuilder Digital Products Shop
After=network.target

[Service]
Type=simple
WorkingDirectory=${INSTALL_DIR}
EnvironmentFile=${INSTALL_DIR}/.env
ExecStart=${INSTALL_DIR}/.venv/bin/uvicorn app.main:app --host \${APP_HOST} --port \${APP_PORT} --proxy-headers --forwarded-allow-ips='*'
Restart=always
RestartSec=3
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}" >/dev/null
systemctl restart "${SERVICE_NAME}"
ok "Service started and enabled on boot."

# Install CLI helper
chmod +x "${INSTALL_DIR}/scripts/cli.sh" "${INSTALL_DIR}/scripts/manage_admin.py"
ln -sf "${INSTALL_DIR}/scripts/cli.sh" "${CLI_BIN}"
ok "Installed CLI command: sitebuilder"

# Optional Nginx + Certbot SSL
if [[ "${SETUP_DOMAIN,,}" == "y"* && -n "${DOMAIN:-}" ]]; then
  info "Installing Nginx and Certbot..."
  apt-get install -y -qq nginx certbot python3-certbot-nginx >/dev/null
  cat > "/etc/nginx/sites-available/${SERVICE_NAME}" <<EOF
server {
    listen 80;
    server_name ${DOMAIN};
    client_max_body_size 220M;

    location / {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 180s;
    }
}
EOF
  ln -sf "/etc/nginx/sites-available/${SERVICE_NAME}" "/etc/nginx/sites-enabled/${SERVICE_NAME}"
  rm -f /etc/nginx/sites-enabled/default
  nginx -t && systemctl reload nginx
  info "Requesting SSL certificate from Let's Encrypt for ${DOMAIN}..."
  if certbot --nginx -d "${DOMAIN}" --non-interactive --agree-tos -m "${SSL_EMAIL}" --redirect; then
    ok "SSL certificate installed!"
  else
    warn "Certbot failed (make sure DNS A record points to ${SERVER_IP} and ports 80/443 are open)."
    warn "You can retry later by running: sitebuilder"
  fi
fi

# Open firewall port if UFW is active
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  if [[ -n "${DOMAIN:-}" ]]; then
    ufw allow 80/tcp >/dev/null 2>&1 || true
    ufw allow 443/tcp >/dev/null 2>&1 || true
  else
    ufw allow "${APP_PORT}/tcp" >/dev/null 2>&1 || true
  fi
fi

echo ""
echo -e "${GREEN}${BOLD}======================================================${NC}"
echo -e "${GREEN}${BOLD}        SiteBuilder installed successfully!           ${NC}"
echo -e "${GREEN}${BOLD}======================================================${NC}"
echo -e "  Storefront URL : ${CYAN}${APP_URL}${NC}"
echo -e "  Admin Panel    : ${CYAN}${APP_URL}/admin${NC}"
echo -e "  SMS Webhook    : ${CYAN}${APP_URL}/api/webhooks/sms${NC}"
if [[ -n "${ADMIN_ID:-}" ]]; then
  echo -e "  Admin Login    : ${BOLD}${ADMIN_ID}${NC}"
  if [[ "${GENERATED_PASS:-0}" == "1" ]]; then
    echo -e "  Admin Password : ${YELLOW}${ADMIN_PASS}${NC} (auto-generated — save this!)"
  fi
fi
echo ""
echo -e "  Run ${BOLD}sitebuilder${NC} anytime to open the management menu."
echo -e "${GREEN}======================================================${NC}"
