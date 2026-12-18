#!/usr/bin/env bash
set -euo pipefail

INSTALL_DIR="/opt/SiteBuilder"
SERVICE_NAME="sitebuilder"
ENV_FILE="${INSTALL_DIR}/.env"

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
RED='\033[0;31m'
BOLD='\033[1m'
NC='\033[0m'

[[ $EUID -eq 0 ]] || { echo -e "${RED}Please run with sudo: sudo sitebuilder${NC}"; exit 1; }
[[ -d "${INSTALL_DIR}" ]] || { echo -e "${RED}SiteBuilder is not installed in ${INSTALL_DIR}.${NC}"; exit 1; }

status_badge() {
  if systemctl is-active --quiet "${SERVICE_NAME}"; then
    echo -e "${GREEN}running${NC}"
  else
    echo -e "${RED}stopped${NC}"
  fi
}

backup_db() {
  local ts dst
  ts="$(date +%Y%m%d-%H%M%S)"
  mkdir -p "${INSTALL_DIR}/data/backups"
  dst="${INSTALL_DIR}/data/backups/sitebuilder-${ts}.db"
  sqlite3 "${INSTALL_DIR}/data/sitebuilder.db" ".backup '${dst}'"
  echo -e "${GREEN}Backup created:${NC} ${dst}"
}

change_port() {
  read -r -p "Enter new port (e.g. 8080): " new_port
  [[ "${new_port}" =~ ^[0-9]+$ ]] || { echo "Invalid port."; return; }
  sed -i "s/^APP_PORT=.*/APP_PORT=${new_port}/" "${ENV_FILE}"
  if [[ -f "/etc/nginx/sites-available/${SERVICE_NAME}" ]]; then
    sed -i "s|proxy_pass http://127.0.0.1:[0-9]*;|proxy_pass http://127.0.0.1:${new_port};|" "/etc/nginx/sites-available/${SERVICE_NAME}"
    nginx -t && systemctl reload nginx
  fi
  systemctl restart "${SERVICE_NAME}"
  echo -e "${GREEN}Port updated to ${new_port}.${NC}"
}

setup_ssl() {
  read -r -p "Domain (e.g. shop.example.com): " domain
  read -r -p "Email for Let's Encrypt: " email
  [[ -n "${domain}" ]] || return
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  apt-get update -qq && apt-get install -y -qq nginx certbot python3-certbot-nginx
  cat > "/etc/nginx/sites-available/${SERVICE_NAME}" <<EOF
server {
    listen 80;
    server_name ${domain};
    client_max_body_size 220M;

    location / {
        proxy_pass http://127.0.0.1:${APP_PORT:-8000};
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
EOF
  ln -sf "/etc/nginx/sites-available/${SERVICE_NAME}" "/etc/nginx/sites-enabled/${SERVICE_NAME}"
  rm -f /etc/nginx/sites-enabled/default
  nginx -t && systemctl reload nginx
  certbot --nginx -d "${domain}" --non-interactive --agree-tos -m "${email}" --redirect
  sed -i "s|^APP_URL=.*|APP_URL=https://${domain}|" "${ENV_FILE}"
  sed -i "s|^APP_HOST=.*|APP_HOST=127.0.0.1|" "${ENV_FILE}"
  sed -i "s|^COOKIE_SECURE=.*|COOKIE_SECURE=true|" "${ENV_FILE}"
  systemctl restart "${SERVICE_NAME}"
  echo -e "${GREEN}HTTPS enabled at https://${domain}${NC}"
}

reset_admin() {
  read -r -p "Admin phone (09...) or email: " ident
  read -r -s -p "New password: " pass
  echo ""
  "${INSTALL_DIR}/.venv/bin/python" "${INSTALL_DIR}/scripts/manage_admin.py" set-admin --identifier "${ident}" --password "${pass}"
}

update_app() {
  echo -e "${CYAN}Backing up database before update...${NC}"
  backup_db || true
  git -C "${INSTALL_DIR}" fetch --all -q
  git -C "${INSTALL_DIR}" reset --hard origin/main -q
  "${INSTALL_DIR}/.venv/bin/pip" install -r "${INSTALL_DIR}/requirements.txt" -q
  systemctl restart "${SERVICE_NAME}"
  echo -e "${GREEN}SiteBuilder updated and restarted!${NC}"
}

uninstall_app() {
  read -r -p "Are you sure you want to uninstall SiteBuilder? (yes/no): " confirm
  [[ "${confirm}" == "yes" ]] || return
  systemctl stop "${SERVICE_NAME}" 2>/dev/null || true
  systemctl disable "${SERVICE_NAME}" 2>/dev/null || true
  rm -f "/etc/systemd/system/${SERVICE_NAME}.service" /usr/local/bin/sitebuilder
  rm -f "/etc/nginx/sites-enabled/${SERVICE_NAME}" "/etc/nginx/sites-available/${SERVICE_NAME}"
  systemctl daemon-reload
  read -r -p "Also delete database & uploaded files in ${INSTALL_DIR}? (yes/no): " deldata
  if [[ "${deldata}" == "yes" ]]; then
    rm -rf "${INSTALL_DIR}"
  else
    echo "Kept ${INSTALL_DIR}/data."
  fi
  echo -e "${YELLOW}SiteBuilder uninstalled.${NC}"
  exit 0
}

show_menu() {
  clear || true
  local ver
  ver="$(cat "${INSTALL_DIR}/VERSION" 2>/dev/null || echo 'v1.0')"
  echo -e "${CYAN}${BOLD}=========================================="
  echo -e "     SiteBuilder Manager (${ver})"
  echo -e "     Status: $(status_badge)"
  echo -e "==========================================${NC}"
  echo "  1. Start service"
  echo "  2. Stop service"
  echo "  3. Restart service"
  echo "  4. View service status"
  echo "  5. View live logs (Ctrl+C to exit)"
  echo "  6. Change port"
  echo "  7. Configure domain & SSL (Nginx + Certbot)"
  echo "  8. Create / reset admin password"
  echo "  9. Show SMS webhook URL & secret"
  echo " 10. Backup database"
  echo " 11. Update SiteBuilder from GitHub"
  echo " 12. Uninstall SiteBuilder"
  echo "  0. Exit"
  echo ""
  read -r -p "Choose an option [0-12]: " choice
  case "${choice}" in
    1) systemctl start "${SERVICE_NAME}" && echo "Started." ;;
    2) systemctl stop "${SERVICE_NAME}" && echo "Stopped." ;;
    3) systemctl restart "${SERVICE_NAME}" && echo "Restarted." ;;
    4) systemctl status "${SERVICE_NAME}" --no-pager ;;
    5) journalctl -u "${SERVICE_NAME}" -f -n 80 ;;
    6) change_port ;;
    7) setup_ssl ;;
    8) reset_admin ;;
    9) "${INSTALL_DIR}/.venv/bin/python" "${INSTALL_DIR}/scripts/manage_admin.py" webhook-info ;;
    10) backup_db ;;
    11) update_app ;;
    12) uninstall_app ;;
    0) exit 0 ;;
    *) echo "Invalid option." ;;
  esac
  echo ""
  read -r -p "Press Enter to return to menu..." _
}

while true; do
  show_menu
done
