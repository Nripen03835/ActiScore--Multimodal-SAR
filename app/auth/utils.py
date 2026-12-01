from flask import session, redirect, url_for, request, jsonify
from functools import wraps
from werkzeug.local import LocalProxy


class AnonymousUser:
    """Mock user object for unauthenticated sessions to prevent missing attribute errors."""
    @property
    def is_authenticated(self):
        return False

    @property
    def is_active(self):
        return False

    @property
    def is_anonymous(self):
        return True

    def get_id(self):
        return None

    def is_admin(self):
        return False


def get_current_user():
    """Return the authenticated, active User from the database, or AnonymousUser."""
    from app.models import User
    from app import db

    info = session.get('user_info')
    if not info or not isinstance(info, dict) or 'id' not in info:
        return AnonymousUser()

    user = db.session.get(User, info['id'])
    if not user or not user.is_active:
        session.pop('user_info', None)
        return AnonymousUser()

    return user


current_user = LocalProxy(get_current_user)


def login_required(f):
    """Require an authenticated, active user."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            if request.path.startswith('/api/') or request.is_json:
                return jsonify({'error': 'Authentication required'}), 401
            return redirect(url_for('auth.login', next=request.full_path.rstrip('?')))
        return f(*args, **kwargs)
    return decorated_function


def login_user(user, remember=False):
    """Store authenticated user identity in the session."""
    session.clear()
    session['user_info'] = {
        'id': user.id,
        'email': user.email,
        'name': user.name,
        'role': user.role,
    }
    session.permanent = bool(remember)


def logout_user():
    """Clear the authenticated user from the session."""
    session.pop('user_info', None)
    session.clear()
