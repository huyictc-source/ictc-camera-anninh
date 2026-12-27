import requests
from app.version import APP_VERSION, GITHUB_REPO


def _parse_ver(tag: str) -> tuple[int, ...]:
    clean = tag.strip().lstrip("vV").split("-")[0]
    parts = []
    for p in clean.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts or [0])


def check_github_update() -> dict:
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    try:
        resp = requests.get(
            url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "ICTC-Camera-AI-Updater"},
            timeout=8,
        )
        if resp.status_code == 404:
            return {
                "ok": True,
                "current_version": APP_VERSION,
                "latest_version": APP_VERSION,
                "has_update": False,
                "message": "Đang sử dụng phiên bản mới nhất.",
                "release_url": f"https://github.com/{GITHUB_REPO}/releases",
                "download_url": "",
                "release_notes": "",
            }
        if not resp.ok:
            return {
                "ok": False,
                "current_version": APP_VERSION,
                "latest_version": APP_VERSION,
                "has_update": False,
                "message": f"Không kiểm tra được bản cập nhật (HTTP {resp.status_code}).",
            }
        data = resp.json()
        latest_tag = data.get("tag_name", APP_VERSION)
        latest_clean = latest_tag.lstrip("vV")
        has_update = _parse_ver(latest_clean) > _parse_ver(APP_VERSION)

        download_url = data.get("html_url", f"https://github.com/{GITHUB_REPO}/releases")
        for asset in data.get("assets", []):
            name = (asset.get("name") or "").lower()
            if name.endswith(".exe") or name.endswith(".zip"):
                download_url = asset.get("browser_download_url", download_url)
                break

        return {
            "ok": True,
            "current_version": APP_VERSION,
            "latest_version": latest_clean,
            "has_update": has_update,
            "message": (
                f"Đã có phiên bản mới v{latest_clean}!"
                if has_update
                else f"Bạn đang dùng phiên bản mới nhất (v{APP_VERSION})."
            ),
            "release_url": data.get("html_url", f"https://github.com/{GITHUB_REPO}/releases"),
            "download_url": download_url,
            "release_notes": (data.get("body") or "")[:600],
            "published_at": data.get("published_at", ""),
        }
    except Exception as e:
        return {
            "ok": False,
            "current_version": APP_VERSION,
            "latest_version": APP_VERSION,
            "has_update": False,
            "message": f"Không thể kết nối máy chủ cập nhật: {e}",
        }
