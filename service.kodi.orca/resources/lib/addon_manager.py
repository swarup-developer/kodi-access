"""Accessible, flat, keyboard-first Add-on Manager & Quick Installer for Kodi.

Replaces Kodi's multi-pane Add-on Browser navigation with clean, spoken select
dialogs powered by Kodi's JSON-RPC API.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from kodi_rpc import call_jsonrpc

ADDON_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("All installed add-ons", "unknown"),
    ("Video add-ons", "xbmc.addon.video"),
    ("Music add-ons", "xbmc.addon.audio"),
    ("Program add-ons", "xbmc.addon.executable"),
    ("PVR / Live TV add-ons", "xbmc.pvrclient"),
    ("Services", "xbmc.service"),
    ("Repositories", "xbmc.addon.repository"),
    ("Disabled add-ons", "__disabled__"),
)


@dataclass(frozen=True)
class AddonItem:
    addon_id: str
    name: str
    version: str = ""
    author: str = ""
    summary: str = ""
    description: str = ""
    addon_type: str = ""
    enabled: bool = True
    broken: bool = False

    def display_label(self) -> str:
        flags: list[str] = []
        if not self.enabled:
            flags.append("disabled")
        if self.broken:
            flags.append("broken")
        suffix = f" ({', '.join(flags)})" if flags else ""
        ver = f" v{self.version}" if self.version else ""
        return f"{self.name}{ver}{suffix}"


def fetch_addons(
    *,
    addon_type: str = "unknown",
    enabled_filter: bool | str = "all",
    executor: Callable[[str], str] | None = None,
) -> list[AddonItem]:
    params = {
        "type": addon_type,
        "enabled": enabled_filter,
        "properties": [
            "name",
            "version",
            "author",
            "summary",
            "description",
            "enabled",
            "broken",
        ],
    }
    res = call_jsonrpc("Addons.GetAddons", params, executor=executor)
    items: list[AddonItem] = []
    for raw in (res or {}).get("addons") or []:
        if not isinstance(raw, dict):
            continue
        aid = str(raw.get("addonid") or "").strip()
        if not aid:
            continue
        items.append(
            AddonItem(
                addon_id=aid,
                name=str(raw.get("name") or aid).strip(),
                version=str(raw.get("version") or "").strip(),
                author=str(raw.get("author") or "").strip(),
                summary=str(raw.get("summary") or "").strip(),
                description=str(raw.get("description") or "").strip(),
                addon_type=str(raw.get("type") or "").strip(),
                enabled=bool(raw.get("enabled", True)),
                broken=bool(raw.get("broken", False)),
            )
        )
    items.sort(key=lambda a: a.name.lower())
    return items


def search_addons(addons: list[AddonItem], query: str) -> list[AddonItem]:
    q = query.strip().lower()
    if not q:
        return list(addons)
    matched = [
        a
        for a in addons
        if q in a.name.lower() or q in a.addon_id.lower() or q in a.summary.lower()
    ]
    matched.sort(key=lambda a: (0 if a.name.lower().startswith(q) else 1, a.name.lower()))
    return matched


def set_addon_enabled(
    addon_id: str,
    enabled: bool,
    *,
    executor: Callable[[str], str] | None = None,
) -> bool:
    res = call_jsonrpc(
        "Addons.SetAddonEnabled",
        {"addonid": addon_id, "enabled": enabled},
        executor=executor,
    )
    return res is not None


def _show_addon_actions(addon: AddonItem, speak: Callable[..., None]) -> None:
    import xbmc  # type: ignore[import-not-found]
    import xbmcgui  # type: ignore[import-not-found]

    dialog = xbmcgui.Dialog()
    actions = [
        "Disable add-on" if addon.enabled else "Enable add-on",
        "Open add-on",
        "Configure settings",
        "View full details",
        "Open Kodi info / uninstall screen",
    ]
    idx = dialog.select(addon.display_label(), actions)
    if idx < 0:
        return
    if idx == 0:
        target = not addon.enabled
        if set_addon_enabled(addon.addon_id, target):
            speak(
                f"{'Enabled' if target else 'Disabled'} {addon.name}",
                interrupt=True,
            )
        else:
            speak(f"Could not change {addon.name}", interrupt=True)
    elif idx == 1:
        xbmc.executebuiltin(f"RunAddon({addon.addon_id})")
    elif idx == 2:
        xbmc.executebuiltin(f"Addon.OpenSettings({addon.addon_id})")
    elif idx == 3:
        details = [
            f"Name: {addon.name}",
            f"ID: {addon.addon_id}",
            f"Version: {addon.version or 'Unknown'}",
            f"Author: {addon.author or 'Unknown'}",
            f"Status: {'Enabled' if addon.enabled else 'Disabled'}",
        ]
        if addon.broken:
            details.append("Warning: Marked broken")
        if addon.summary:
            details.append(f"\nSummary:\n{addon.summary}")
        if addon.description:
            details.append(f"\nDescription:\n{addon.description}")
        dialog.textviewer(addon.name, "\n".join(details))
    elif idx == 4:
        xbmc.executebuiltin(f"Addon.OpenInfo({addon.addon_id})")


def open_addon_manager(*, speak: Callable[..., None]) -> None:
    import xbmc  # type: ignore[import-not-found]
    import xbmcgui  # type: ignore[import-not-found]

    dialog = xbmcgui.Dialog()
    menu = [
        "Search installed add-ons",
        "Install add-on from ZIP file",
        "Install add-on from repository",
        "Check for add-on updates",
    ] + [label for label, _ in ADDON_CATEGORIES]

    idx = dialog.select("Accessible Add-on Manager", menu)
    if idx < 0:
        return
    if idx == 0:
        query = dialog.input("Search add-ons by name")
        if not query or not query.strip():
            return
        addons = search_addons(fetch_addons(), query)
        if not addons:
            speak("No matching add-ons found", interrupt=True)
            return
        pick = dialog.select(f"Add-on results ({len(addons)})", [a.display_label() for a in addons])
        if pick >= 0:
            _show_addon_actions(addons[pick], speak)
    elif idx == 1:
        speak("Opening file browser to install ZIP", interrupt=True)
        xbmc.executebuiltin("InstallFromZip")
    elif idx == 2:
        speak("Opening repositories", interrupt=True)
        xbmc.executebuiltin("ActivateWindow(addonbrowser,addons://repos/,return)")
    elif idx == 3:
        xbmc.executebuiltin("UpdateAddonRepos")
        xbmc.executebuiltin("UpdateLocalAddons")
        speak("Checking repositories for add-on updates", interrupt=True)
    else:
        cat_label, cat_type = ADDON_CATEGORIES[idx - 4]
        if cat_type == "__disabled__":
            addons = fetch_addons(addon_type="unknown", enabled_filter=False)
        else:
            addons = fetch_addons(addon_type=cat_type, enabled_filter="all")
        if not addons:
            speak(f"No add-ons in {cat_label}", interrupt=True)
            return
        pick = dialog.select(f"{cat_label} ({len(addons)})", [a.display_label() for a in addons])
        if pick >= 0:
            _show_addon_actions(addons[pick], speak)
