from __future__ import annotations

from obspy.clients.fdsn import Client


def _normalize_base_url(base_url: str) -> str:
    """Normalize a user/provider identifier into a usable ObsPy base_url.

    ObsPy does not currently define an "EARTHSCOPE" shortcut. EarthScope/IRIS
    services are reachable at https://service.iris.edu.
    """
    b = (base_url or "").strip()
    if not b:
        return "https://service.iris.edu"

    upper = b.upper()
    if upper in {"IRIS", "EARTHSCOPE", "EARTHSCOPE/IRIS", "SAGE"}:
        # Canonical host post cloud transition.
        return "https://service.earthscope.org"

    # Avoid an ObsPy redirect edge case when credentials are set.
    if b.startswith("http://service.iris.edu"):
        return b.replace("http://service.iris.edu", "https://service.iris.edu", 1)

    if b.startswith("http://service.earthscope.org"):
        return b.replace(
            "http://service.earthscope.org", "https://service.earthscope.org", 1
        )

    return b


def make_fdsn_client(
    base_url: str,
    user: str | None = None,
    password: str | None = None,
) -> Client:
    resolved = _normalize_base_url(base_url)
    user_clean = (user or "").strip() or None
    password_clean = (password or "").strip() or None
    has_auth = bool(user_clean and password_clean)
    # force_redirect=True avoids failures when credentials are set and the
    # service performs http(s) redirects.
    # Pass credentials at construction time for compatibility with ObsPy
    # versions/providers that decide queryauth behavior during init.
    client = Client(
        resolved,
        user=user_clean if has_auth else None,
        password=password_clean if has_auth else None,
        _discover_services=False,
        force_redirect=True,
    )
    return client
