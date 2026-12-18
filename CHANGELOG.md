# Changelog

All notable changes to **SiteBuilder** by **Mohammadrasoul Mohammadi (`mohammadimr6156`)** will be documented in this file.

---

## [v1.0] - 2026-12-18
### Added
- Initial public release of **SiteBuilder**, a self-hosted Persian RTL digital products online shop.
- Responsive storefront with desktop navigation, mobile bottom bar, light/dark mode, slide-over cart drawer, live search, catalog filters, and product variants.
- Support for four digital product delivery types: downloadable files, instant license keys (with bulk import and atomic reservation), hybrid (file + license), and secret links.
- Unified one-step phone/email login and registration, customer dashboard, order history, downloads/licenses vault, and wishlist.
- Discount coupon engine (percentage with optional cap or fixed amount, minimum order, total/per-user usage limits, and expiry dates).
- Automated card-to-card payment workflow with unique reserved amounts, countdown timer, live verification page, and payment receipt upload.
- Intelligent Persian bank SMS webhook parser (`/api/webhooks/sms`) supporting major Iranian banks, Rial-to-Toman conversion, deposit vs. withdrawal detection, balance exclusion, deduplication, audit logs, and live parser tester.
- Complete admin dashboard with revenue analytics chart, product/category/license/order/coupon/customer management, UTF-8 BOM CSV exports, SMS gateway settings, optional Telegram notifications, and one-click SQLite database backup.
- One-line Linux installer (`install.sh`) and interactive `sitebuilder` CLI management menu with `systemd`, optional Nginx reverse proxy, and Let's Encrypt SSL support.
- Automated test suite covering the SMS parser, payment matching, coupons, checkout lifecycle, and security controls.
