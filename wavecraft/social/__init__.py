"""
Share each YouTube release on other platforms: the Short's clip posted
natively, with the best way back to the full song each platform allows.

Standalone: nothing here imports from the rest of YTAuto, so another
channel's pipeline can use it as-is with its own profile. See SOCIAL.md.

    from social import Release, load_profile, share

    report = share(Release(youtube_id="...", name="...", genre="...", clip="teaser.mp4"),
                   load_profile("wavecraft"))
    print(report.summary())

Or from a terminal: python -m social --help
"""
from social.profile import Profile, load_profile
from social.release import Release
from social.runner import Report, share

__all__ = ["Profile", "Release", "Report", "load_profile", "share"]
