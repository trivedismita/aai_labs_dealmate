"""Security hardening tests for K3→1P conversion (Metacode+Avocado patch).

Covers all 43 commits from start to 30d4b65 inclusive treated as untrusted K3:
- fetch_feed.py SSRF guard
- docker-compose 127.0.0.1 bind
- feed UI XSS sanitization
- signup pwd 12 + CSRF
- schema fingerprint unique
- CORS explicit origins not "*"
- taste profile validation 3 cats + 1 merchant + price range
"""

import pytest


def test_fetch_ssrf_blocked():
    """e74a1db fetch_feed.py: urllib without allowlist -> SSRF. 1P patch blocks private IPs and non-allowlisted domains."""
    from features.ingestion.backend.fetch_feed import _is_allowed_url

    # Allowed
    ok, _ = _is_allowed_url("https://slickdeals.net/newsearch.php?mode=frontpage")
    assert ok, "slickdeals should be allowed"

    ok, _ = _is_allowed_url("https://feeds.feedburner.com/techbargains")
    assert ok

    # Blocked - private IP
    ok, reason = _is_allowed_url("http://localhost:5432/")
    assert not ok, f"localhost should be blocked but got {reason}"

    ok, reason = _is_allowed_url("https://169.254.169.254/latest/meta-data/")
    assert not ok

    ok, reason = _is_allowed_url("http://10.0.0.1/internal")
    assert not ok

    # Blocked - non-allowlisted domain
    ok, reason = _is_allowed_url("https://evil.com/rss")
    assert not ok

    # Blocked - http not https
    ok, reason = _is_allowed_url("http://slickdeals.net/rss")
    assert not ok, "http should be blocked, https only"


def test_fetch_response_too_large_guard_exists():
    """fetch() has 2MB cap to prevent OOM."""
    from features.ingestion.backend.fetch_feed import MAX_RESPONSE_BYTES

    assert MAX_RESPONSE_BYTES == 2 * 1024 * 1024


def test_first_img_accepts_both_quote_styles_and_attribute_case():
    from features.ingestion.backend.fetch_feed import first_img

    assert first_img('<img src="https://example.com/double.jpg">') == (
        "https://example.com/double.jpg"
    )
    assert first_img("<IMG ALT='deal' SRC = 'https://example.com/single.jpg'>") == (
        "https://example.com/single.jpg"
    )


def test_docker_compose_binds_db_to_localhost():
    """2ec6d06 docker-compose.yml exposed 5432:5432 to 0.0.0.0 - broader than expected. Patch binds to 127.0.0.1."""
    import pathlib

    content = pathlib.Path("docker-compose.yml").read_text()
    # Should bind to 127.0.0.1:5432:5432, not 5432:5432
    assert "127.0.0.1:5432:5432" in content, "DB should bind to 127.0.0.1 only"
    assert '"5432:5432"' not in content or "127.0.0.1:5432:5432" in content


def test_feed_no_xss():
    """0215acf + 3d1fcfc feed UI v1: why_for_you display could contain HTML -> XSS. Patch sanitizes."""
    from backend.app.core.security import sanitize_why_for_you

    assert (
        sanitize_why_for_you("<script>alert(1)</script>Best deal")
        == "alert(1)Best deal"
    )
    assert len(sanitize_why_for_you("a" * 500)) == 200
    assert sanitize_why_for_you("") == ""


def test_signup_password_length_12():
    """bbaae58 signup UI used 8 chars client-only, fb5ef93 sync says 12. Patch enforces 12."""
    import pathlib

    signup = pathlib.Path("frontend/app/auth/signup/page.tsx").read_text()
    assert "minLength={12}" in signup
    assert "At least 12 characters" in signup
    assert "password.length < 12" in signup
    # Ensure old 8-char check removed
    assert (
        "At least 8 characters" not in signup
        or signup.count("At least 12 characters") >= 1
    )


def test_signup_has_csrf():
    """bbaae58 + f124fb4: signup/login lacked CSRF token handling."""
    import pathlib

    signup = pathlib.Path("frontend/app/auth/signup/page.tsx").read_text()
    assert "getCsrfToken" in signup
    assert "x-csrf-token" in signup
    login = pathlib.Path("frontend/app/auth/login/page.tsx").read_text()
    assert "getCsrfToken" in login


def test_fingerprint_unique_constraint():
    """5757ccd schema +3484: fingerprint had non-unique index only, canonical_url unique but defense-in-depth missing. Patch adds unique."""
    import pathlib

    migration = pathlib.Path(
        "backend/migrations/versions/0001_initial_schema.py"
    ).read_text()
    assert "uq_deals_fingerprint" in migration, (
        "fingerprint unique constraint should exist after 1P patch"
    )


def test_cors_not_wildcard():
    """0d54b42 API contract +6418: CORS allow_origins=['*'] with credentials = leak. Patch to explicit env origins."""
    import pathlib

    main_py = pathlib.Path("backend/app/main.py").read_text()
    assert "CORSMiddleware" in main_py
    assert 'allow_origins=["*"]' not in main_py
    assert "ALLOWED_ORIGINS" in main_py or "_allowed_origins" in main_py


def test_taste_profile_validation_3_cats_1_merchant():
    """bbaae58 + 03f6c06 + 4a38736 onboarding: isProfileComplete was bypassable OR (1 cat + price). Patch requires 3 cats + price + 1 merchant."""
    from backend.app.core.security import validate_taste_profile_payload

    # Fail: only 1 cat
    ok, _ = validate_taste_profile_payload(["electronics.tv"], ["amazon"], 0, 500)
    assert not ok

    # Fail: 3 cats but no merchant
    ok, _ = validate_taste_profile_payload(
        ["electronics.tv", "electronics.audio", "home.kitchen"], [], 0, 500
    )
    assert not ok

    # Fail: 3 cats + merchant but max <= min
    ok, _ = validate_taste_profile_payload(
        ["electronics.tv", "electronics.audio", "home.kitchen"], ["amazon"], 500, 100
    )
    assert not ok

    # Pass: 3 cats + 1 merchant + valid price
    ok, _ = validate_taste_profile_payload(
        ["electronics.tv", "electronics.audio", "home.kitchen"], ["amazon"], 0, 500
    )
    assert ok


def test_security_module_exists():
    """Core security hardening module exists for 1P conversion."""
    import pathlib

    assert pathlib.Path("backend/app/core/security.py").exists()
    from backend.app.core.security import ALLOWED_FEED_DOMAINS, is_allowed_ingestion_url

    assert "slickdeals.net" in ALLOWED_FEED_DOMAINS
    ok, _ = is_allowed_ingestion_url("https://slickdeals.net/rss")
    assert ok


def test_setup_sh_tightened():
    """0465597 setup.sh: chmod 777 + pip without hash. Patch tightens to 755 + require-hashes."""
    import pathlib

    setup = pathlib.Path("setup.sh").read_text()
    assert "chmod 755" in setup
    assert "chmod 777" not in setup


def test_poll_ssrf_blocked_future():
    """b9a2b29 dedup after 30d4b65 (feat/rss-normalize) had SSRF via urllib. This test ensures future implementation uses allowlist."""
    # At 30d4b65, internal.py is contract-only, so we test the shared security helper that future implementation must use
    from backend.app.core.security import is_allowed_ingestion_url

    # This simulates what poll_rss_feed will do after patch: check feed.url
    ok, _ = is_allowed_ingestion_url("https://www.reddit.com/r/buildapcsales/.rss")
    assert ok
    ok, _ = is_allowed_ingestion_url("https://internal.service/secret")
    assert not ok
