import argparse
from getpass import getpass
from pymongo.errors import DuplicateKeyError
from werkzeug.security import generate_password_hash
from extensions import mongo
from utils.db_init import build_user_doc, init_db_indexes


def seed_admin_user(email, password):
    """Create an initial administrator user in MongoDB."""
    normalized_email = email.strip().lower()
    if not normalized_email or "@" not in normalized_email:
        raise ValueError("A valid email address is required.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")

    init_db_indexes(mongo.db)
    existing = mongo.db.users.find_one({"email": normalized_email})
    if existing:
        raise ValueError(f"An account with email '{normalized_email}' already exists.")

    admin_doc = build_user_doc(
        email=normalized_email,
        password_hash=generate_password_hash(password),
        role="admin",
        is_active=True,
    )
    try:
        result = mongo.db.users.insert_one(admin_doc)
    except DuplicateKeyError as exc:
        raise ValueError(f"An account with email '{normalized_email}' already exists.") from exc
    return result.inserted_id


def main():
    parser = argparse.ArgumentParser(description="Seed an initial SIMS administrator account.")
    parser.add_argument("--email", help="Administrator email address")
    parser.add_argument("--password", help="Administrator password (min 8 characters)")
    args = parser.parse_args()

    email = args.email or input("Admin email: ").strip()
    password = args.password or getpass("Admin password (min 8 chars): ")
    if not args.password:
        confirm = getpass("Confirm password: ")
        if password != confirm:
            raise SystemExit("Error: Passwords do not match.")

    from app import create_app

    app = create_app()
    with app.app_context():
        try:
            user_id = seed_admin_user(email, password)
            print(f"Admin account created successfully (id={user_id}, email={email.strip().lower()}).")
        except ValueError as err:
            raise SystemExit(f"Error: {err}")


if __name__ == "__main__":
    main()
