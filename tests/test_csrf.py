"""Tests for the CSRF profile-update demonstration."""

from app.security import MODE_SECURE, MODE_VULNERABLE


def login_as_alice(blog_client):
    """Authenticate the test browser and return the profile response."""
    blog_client.post(
        "/login",
        data={"username": "alice", "password": "alice123"},
    )
    return blog_client.get("/profile")


def extract_csrf_token(response):
    """Extract the hidden form token without adding a parser dependency."""
    marker = b'name="csrf_token" value="'
    start = response.data.index(marker) + len(marker)
    end = response.data.index(b'"', start)
    return response.data[start:end].decode()


def get_alice_bio(blog_app):
    with blog_app.app_context():
        from app.db import get_db

        return get_db().execute(
            "SELECT bio FROM users WHERE username = 'alice'"
        ).fetchone()["bio"]


def set_mode(lab_client, mode):
    return lab_client.post("/security/toggle", data={"mode": mode})


def test_secure_mode_requires_valid_csrf_token(blog_client, lab_client, blog_app):
    """A missing or invalid token cannot change profile state in Secure Mode."""
    assert set_mode(lab_client, MODE_SECURE).status_code == 302
    profile = login_as_alice(blog_client)
    original_bio = get_alice_bio(blog_app)

    missing = blog_client.post(
        "/profile/update", data={"bio": "Forged update"}, follow_redirects=False
    )
    assert missing.status_code == 403

    invalid = blog_client.post(
        "/profile/update",
        data={"bio": "Forged update", "csrf_token": "wrong-token"},
        follow_redirects=False,
    )
    assert invalid.status_code == 403
    assert get_alice_bio(blog_app) == original_bio

    token = extract_csrf_token(profile)
    legitimate = blog_client.post(
        "/profile/update",
        data={"bio": "Legitimate secure update", "csrf_token": token},
        follow_redirects=True,
    )
    assert legitimate.status_code == 200
    assert b"Legitimate secure update" in legitimate.data


def test_vulnerable_mode_accepts_forged_profile_update(blog_client, lab_client, blog_app):
    """The intentionally vulnerable mode accepts the cookie-only forged request."""
    assert set_mode(lab_client, MODE_VULNERABLE).status_code == 302
    login_as_alice(blog_client)

    forged = blog_client.post(
        "/profile/update",
        data={"bio": "Profile changed by a forged cross-site request"},
        follow_redirects=True,
    )
    assert forged.status_code == 200
    assert b"Profile changed by a forged cross-site request" in forged.data
    assert get_alice_bio(blog_app) == "Profile changed by a forged cross-site request"


def test_csrf_attacker_page_is_available_only_on_lab_server(lab_client, blog_client):
    """The simulated attacker page is not exposed by the target blog server."""
    response = lab_client.get("/lab/csrf-attacker")
    assert response.status_code == 200
    assert b"Submit Forged Profile Update" in response.data
    assert blog_client.get("/lab/csrf-attacker").status_code == 404
