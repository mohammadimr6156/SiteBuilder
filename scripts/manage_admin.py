#!/usr/bin/env python3
"""CLI helper to create or reset an admin account safely."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.database import Base, SessionLocal, engine
from app.models import User
from app.security import hash_password, parse_identifier
from app.services.settings_svc import get_setting


def main() -> int:
    parser = argparse.ArgumentParser(description="SiteBuilder admin helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_reset = sub.add_parser("set-admin", help="Create or update admin credentials")
    p_reset.add_argument("--name", default="مدیر فروشگاه")
    p_reset.add_argument("--identifier", required=True)
    p_reset.add_argument("--password", required=True)

    sub.add_parser("webhook-info", help="Print webhook URL and secret")

    args = parser.parse_args()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if args.cmd == "set-admin":
            phone, email = parse_identifier(args.identifier)
            if not phone and not email:
                email = args.identifier.strip().lower()
            user = None
            if phone:
                user = db.query(User).filter(User.phone == phone).first()
            if not user and email:
                user = db.query(User).filter(User.email == email).first()
            if not user:
                user = User(
                    name=args.name.strip() or "مدیر فروشگاه",
                    phone=phone,
                    email=email,
                    password_hash=hash_password(args.password),
                    is_admin=True,
                    is_active=True,
                )
                db.add(user)
            else:
                user.name = args.name.strip() or user.name
                user.password_hash = hash_password(args.password)
                user.is_admin = True
                user.is_active = True
            db.commit()
            print(f"OK: Admin account ready for {user.identifier}")
            return 0

        if args.cmd == "webhook-info":
            url = get_setting(db, "site_url", "http://localhost:8000").rstrip("/")
            secret = get_setting(db, "sms_webhook_secret", "")
            print(f"URL:    {url}/api/webhooks/sms")
            print(f"Secret: {secret}")
            print(f"Full:   {url}/api/webhooks/sms?secret={secret}")
            return 0
    finally:
        db.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
