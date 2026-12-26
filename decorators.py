from functools import wraps
from flask import abort
from flask_login import current_user


def role_required(required_role):
    """Restrict a route to authenticated, active users with a specific role."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapped_view(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            if not current_user.is_active:
                abort(403)
            if getattr(current_user, "role", None) != required_role:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped_view

    return decorator


student_required = role_required("student")
admin_required = role_required("admin")
