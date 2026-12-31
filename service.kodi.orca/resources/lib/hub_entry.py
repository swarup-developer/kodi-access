"""Script entrypoint so Kodi Access Hub can also be launched from Add-ons."""

from __future__ import annotations

import xbmc  # type: ignore[import-not-found]


def main() -> None:
    xbmc.executebuiltin("NotifyAll(service.kodi.orca,ACCESS_HUB)")


if __name__ == "__main__":
    main()
