from bson import ObjectId
from flask_login import UserMixin
from extensions import mongo


class User(UserMixin):
    """Flask-Login user wrapper backed by the MongoDB users collection."""

    def __init__(self, user_doc):
        self.doc = user_doc
        self.id = str(user_doc["_id"])
        self.object_id = user_doc["_id"]
        self.email = user_doc["email"]
        self.password_hash = user_doc["password_hash"]
        self.role = user_doc.get("role", "student")
        self._is_active = bool(user_doc.get("is_active", True))
        self.must_reset_password = bool(user_doc.get("must_reset_password", False))

    @property
    def is_active(self):
        """Return whether the account is enabled (deactivated users cannot sign in)."""
        return self._is_active

    @property
    def is_admin(self):
        """Return True when the user has the admin role."""
        return self.role == "admin"

    @property
    def is_student(self):
        """Return True when the user has the student role."""
        return self.role == "student"

    @classmethod
    def get_by_id(cls, user_id):
        """Load a User by string ObjectId, returning None if invalid or missing."""
        if not ObjectId.is_valid(user_id):
            return None
        doc = mongo.db.users.find_one({"_id": ObjectId(user_id)})
        return cls(doc) if doc else None

    @classmethod
    def get_by_email(cls, email):
        """Load a User by normalized lowercase email address."""
        if not email:
            return None
        doc = mongo.db.users.find_one({"email": email.strip().lower()})
        return cls(doc) if doc else None
