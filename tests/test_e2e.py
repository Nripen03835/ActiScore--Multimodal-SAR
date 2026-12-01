import io
import os
import tempfile
import pytest
from werkzeug.security import generate_password_hash
from app import create_app, db
from app.models import User
from config import TestingConfig


@pytest.fixture
def app():
    upload_dir = tempfile.mkdtemp()

    class LocalTestConfig(TestingConfig):
        UPLOAD_FOLDER = upload_dir
        SECRET_KEY = 'test-secret-key-for-pytest-only'

    application = create_app(LocalTestConfig)
    with application.app_context():
        db.create_all()
        user = User(
            name='Test User',
            email='user@example.com',
            password_hash=generate_password_hash('Password123!'),
            role='user',
            is_active=True,
        )
        admin = User(
            name='Admin User',
            email='admin@example.com',
            password_hash=generate_password_hash('AdminPass123!'),
            role='admin',
            is_active=True,
        )
        inactive = User(
            name='Inactive User',
            email='inactive@example.com',
            password_hash=generate_password_hash('Password123!'),
            role='user',
            is_active=False,
        )
        db.session.add_all([user, admin, inactive])
        db.session.commit()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, email, password, next_url=None):
    url = '/auth/login' + (f'?next={next_url}' if next_url else '')
    return client.post(url, data={'email': email, 'password': password}, follow_redirects=False)


# ---------------------------------------------------------------------------
# 1. Public Pages, Security Headers & Error Handlers
# ---------------------------------------------------------------------------

def test_public_pages_and_security_headers(client):
    for path in ['/', '/documentation', '/api-reference', '/contact', '/privacy', '/faq', '/api/health']:
        res = client.get(path)
        assert res.status_code == 200, f"{path} returned {res.status_code}"
        assert res.headers.get('X-Content-Type-Options') == 'nosniff'
        assert res.headers.get('X-Frame-Options') == 'SAMEORIGIN'
        assert res.headers.get('Referrer-Policy') == 'strict-origin-when-cross-origin'


def test_404_renders_cleanly(client):
    res = client.get('/this-route-does-not-exist')
    assert res.status_code == 404
    assert b'Page not found' in res.data


def test_contact_submit(client):
    res = client.post('/contact/submit', json={
        'firstName': 'Jane',
        'lastName': 'Doe',
        'email': 'jane@example.com',
        'subject': 'general',
        'message': 'Testing contact form submission.',
    })
    assert res.status_code == 200
    data = res.get_json()
    assert data['success'] is True
    assert 'ticket_id' in data


# ---------------------------------------------------------------------------
# 2. Authentication, Session Integrity, Open Redirect & CSRF
# ---------------------------------------------------------------------------

def test_unauthenticated_redirects_and_api_401(client):
    for path in ['/dashboard', '/profile', '/projects', '/reports', '/actiscore/multimodal-emotion', '/ai/chatbot']:
        res = client.get(path)
        assert res.status_code == 302
        assert '/auth/login' in res.headers['Location']

    api_res = client.get('/api/user/stats')
    assert api_res.status_code == 401
    assert api_res.get_json()['error'] == 'Authentication required'


def test_registration_validation_and_success(client):
    # Short password rejected
    res = client.post('/auth/register', data={
        'name': 'Bob',
        'email': 'bob@example.com',
        'password': 'short',
        'password_confirm': 'short',
    }, follow_redirects=True)
    assert b'at least 8 characters' in res.data

    # Valid registration
    res = client.post('/auth/register', data={
        'name': 'Bob Builder',
        'email': 'Bob@Example.com',
        'password': 'StrongPassword1!',
        'password_confirm': 'StrongPassword1!',
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b'Welcome back, Bob Builder' in res.data


def test_login_open_redirect_blocked_and_inactive_rejected(client):
    # Open redirect attempts
    for evil in ['//evil.com', 'https://evil.com', '/\\evil.com']:
        res = login(client, 'user@example.com', 'Password123!', next_url=evil)
        assert res.status_code == 302
        assert res.headers['Location'].endswith('/dashboard')
        client.get('/auth/logout')

    # Safe relative redirect works
    res = login(client, 'user@example.com', 'Password123!', next_url='/projects')
    assert res.status_code == 302
    assert res.headers['Location'].endswith('/projects')
    client.get('/auth/logout')

    # Inactive user blocked
    res = login(client, 'inactive@example.com', 'Password123!')
    assert res.status_code == 200
    assert b'deactivated' in res.data


def test_forged_session_user_not_restored(client, app):
    with client.session_transaction() as sess:
        sess['user_info'] = {'id': 99999, 'email': 'ghost@evil.com', 'name': 'Ghost', 'role': 'admin'}

    res = client.get('/dashboard')
    assert res.status_code == 302
    assert '/auth/login' in res.headers['Location']

    with app.app_context():
        assert User.query.filter_by(email='ghost@evil.com').first() is None


def test_csrf_enforced_when_enabled(app):
    app.config['WTF_CSRF_ENABLED'] = True
    c = app.test_client()
    res = c.post('/auth/login', data={'email': 'user@example.com', 'password': 'Password123!'})
    assert res.status_code == 400
    app.config['WTF_CSRF_ENABLED'] = False


# ---------------------------------------------------------------------------
# 3. Core User Features E2E
# ---------------------------------------------------------------------------

def test_user_pages_and_actiscore_e2e(client):
    login(client, 'user@example.com', 'Password123!')

    for path in ['/dashboard', '/profile', '/projects', '/reports',
                 '/actiscore/multimodal-emotion', '/actiscore/live-webcam']:
        res = client.get(path)
        assert res.status_code == 200, f"{path} failed with {res.status_code}"

    # Attendance redirect
    att_redir = client.get('/actiscore/attendance-monitoring')
    assert att_redir.status_code == 302
    assert '/ai/attendance-monitoring' in att_redir.headers['Location']

    # Upload & process video
    res = client.post('/actiscore/process-video', data={
        'video': (io.BytesIO(b'fake-mp4-data'), 'sample.mp4')
    }, content_type='multipart/form-data')
    assert res.status_code == 200
    payload = res.get_json()
    video_id = payload['video_info']['id']
    assert len(payload['fer_results']) > 0
    assert len(payload['ser_results']) > 0
    assert len(payload['fusion_results']) > 0

    # Fetch stored results
    res2 = client.get(f'/actiscore/results/{video_id}')
    assert res2.status_code == 200
    assert res2.get_json()['video_info']['id'] == video_id


def test_intellilearn_all_features_e2e(client):
    login(client, 'user@example.com', 'Password123!')

    # 1. Legal Summarizer (text + file)
    assert client.get('/ai/legal-summarizer').status_code == 200
    res = client.post('/ai/summarize-legal-document', data={
        'text_input': 'This Agreement is entered into by Party A and Party B. Both parties agree to maintain strict confidentiality for a period of five years.'
    })
    assert res.status_code == 200
    assert 'summary' in res.get_json()

    res_file = client.post('/api/upload/document', data={
        'document': (io.BytesIO(b'Sample legal text'), 'contract.txt')
    }, content_type='multipart/form-data')
    assert res_file.status_code == 200

    # 2. Research Recommender
    assert client.get('/ai/research-recommender').status_code == 200
    res = client.post('/ai/recommend-papers', json={'query': 'emotion recognition', 'keywords': ['FER', 'SER']})
    assert res.status_code == 200
    assert res.get_json()['total_found'] > 0

    # 3. Video Summarizer
    assert client.get('/ai/video-summarizer').status_code == 200
    res = client.post('/ai/summarize-video', json={
        'video_url': 'https://example.com/lecture.mp4',
        'summary_type': 'educational',
        'options': {'enableAudioConversion': True}
    })
    assert res.status_code == 200
    assert 'summary' in res.get_json()

    # 4. Startup Predictor
    assert client.get('/ai/startup-predictor').status_code == 200
    res = client.post('/ai/predict-startup', json={
        'name': 'ActiAI',
        'team_size': 8,
        'funding_amount': 1500000,
        'product_stage': 'beta'
    })
    assert res.status_code == 200
    assert 0 <= res.get_json()['success_probability'] <= 1

    # 5. Knowledge Graph
    assert client.get('/ai/knowledge-graph').status_code == 200
    res = client.post('/ai/get-knowledge-graph', json={'topic': 'Quantum Computing'})
    assert res.status_code == 200
    kg = res.get_json()
    assert kg['graph_data']['nodes'][0]['label'] == 'Quantum Computing'

    # 6. Chatbot
    assert client.get('/ai/chatbot').status_code == 200
    res = client.post('/ai/chat', json={'message': 'How does fusion work?', 'context': 'actiscore'})
    assert res.status_code == 200
    assert 'response' in res.get_json()

    # 7. Attendance Monitoring
    assert client.get('/ai/attendance-monitoring').status_code == 200
    res = client.post('/ai/record-attendance', json={
        'people_count': 12,
        'engagement_score': '88%',
        'dominant_emotion': 'Happy'
    })
    assert res.status_code == 200
    assert res.get_json()['dominant_emotion'] == 'Happy'

    # 8. User stats API
    stats = client.get('/api/user/stats')
    assert stats.status_code == 200
    assert stats.get_json()['total_summaries'] >= 1


# ---------------------------------------------------------------------------
# 4. Admin Authorization & Console E2E
# ---------------------------------------------------------------------------

def test_admin_routes_and_authorization(client, app):
    # Regular user blocked from admin
    login(client, 'user@example.com', 'Password123!')
    res = client.get('/admin/dashboard')
    assert res.status_code == 302
    client.get('/auth/logout')

    # Admin user can access all admin pages
    login(client, 'admin@example.com', 'AdminPass123!')
    for path in ['/admin/dashboard', '/admin/users', '/admin/users/1',
                 '/admin/content?type=videos', '/admin/content?type=summaries',
                 '/admin/content?type=papers', '/admin/analytics',
                 '/admin/system-info', '/admin/settings']:
        r = client.get(path)
        assert r.status_code == 200, f"{path} failed with {r.status_code}"

    # Toggle user 1 status
    r_toggle = client.post('/admin/users/1/toggle-status')
    assert r_toggle.status_code == 200
    assert r_toggle.get_json()['is_active'] is False

    # Admin cannot deactivate themselves (user 2)
    r_self = client.post('/admin/users/2/toggle-status')
    assert r_self.status_code == 400
