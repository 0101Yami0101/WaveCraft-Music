"""
Safe intake: the only way anything from the internet enters OmniteK.

    from intake import fetch_text, fetch_media

    page = fetch_text("https://example.com/announcement")   # text only, any public https site
    clip = fetch_media("https://videos.pexels.com/...", "video")  # allowlisted sites only

Every call returns an IntakeResult; nothing raises for a bad download, it is
just refused (result.ok is False, result.reason says why) and logged.

Why it's built this way (see PLAN.md section 3):
  - it runs in a throwaway cloud container with no secrets and no storage
    (modal_app.py: intake_batch), never on the PC;
  - files come only from an allowlist; other sites give text, never files;
  - every URL is https, resolves to a public address (no reaching into
    private networks), and redirects are checked hop by hop;
  - sizes and durations are capped before and while downloading;
  - a file must really be what it claims (its first bytes are checked);
  - ClamAV scans it, and if the scanner can't run the file is refused;
  - media is re-encoded into a brand-new file, which drops anything hidden
    inside the original;
  - fetched text is marked as untrusted data before any LLM sees it.
"""
from intake.core import IntakeResult, fetch_media, fetch_text  # noqa: F401
from intake.text import as_untrusted, UNTRUSTED_RULE  # noqa: F401
