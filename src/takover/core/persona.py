"""MascotProfile seam: decouples core host logic from mascot branding and copy.

All user-facing lore strings and icon references live here so copy tweaks
happen in one place and future multi-mascot profiles require zero changes
to host or tray logic.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MascotProfile:
    id: str
    app_name: str
    tooltip: str
    status_label: str
    status_bite_1_label: str
    status_bite_2_label: str
    status_bite_3_label: str
    exit_label: str
    exit_all_label: str = "BAKU BAKU!"
    gift_idle_label: str = "A mysterious gift..."
    gift_multi_status_template: str = "You dropped {count} cookies here..."
    keep_in_tray_label: str = "Keep in tray"
    open_box_label: str = "Open gift box"
    put_cookie_in_tray_label: str = "Put in tray"
    take_out_cookie_label: str = "Take out"
    drop_into_tray_mode_label: str = "Drop into tray"
    put_away_label: str = "Yeet it into the void"
    put_away_with_cookies_label: str = "BAKU BAKU! then yeet it into the void"
    icon_filename: str = "takover.ico"


DEFAULT_PROFILE = MascotProfile(
    id="takodachi",
    app_name="Takover",
    tooltip="Takover — A mysterious gift box waits in your tray.",
    status_label="You dropped a cookie here...",
    status_bite_1_label="You took a bite...",
    status_bite_2_label="Halfway gone...",
    status_bite_3_label="Just one bite left...",
    exit_label="Paku Paku",
    exit_all_label="BAKU BAKU!",
    gift_idle_label="A mysterious gift...",
    gift_multi_status_template="You dropped {count} cookies here...",
    keep_in_tray_label="Keep in tray",
    open_box_label="Open gift box",
    put_cookie_in_tray_label="Put in tray",
    take_out_cookie_label="Take out",
    drop_into_tray_mode_label="Drop into tray",
    put_away_label="Yeet it into the void",
    put_away_with_cookies_label="BAKU BAKU! then yeet it into the void",
    icon_filename="takover.ico",
)


def get_default_profile() -> MascotProfile:
    """Return the built-in Episode Zero default mascot profile."""
    return DEFAULT_PROFILE


def validate_profile(profile: MascotProfile) -> list[str]:
    """Validate that required profile fields are non-empty strings."""
    errors: list[str] = []
    for field_name in (
        "id",
        "app_name",
        "tooltip",
        "status_label",
        "status_bite_1_label",
        "status_bite_2_label",
        "status_bite_3_label",
        "exit_label",
        "exit_all_label",
        "gift_idle_label",
        "gift_multi_status_template",
        "keep_in_tray_label",
        "open_box_label",
        "put_cookie_in_tray_label",
        "take_out_cookie_label",
        "drop_into_tray_mode_label",
        "put_away_label",
        "put_away_with_cookies_label",
        "icon_filename",
    ):
        value = getattr(profile, field_name)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"MascotProfile.{field_name} must be a non-empty string")
    return errors
