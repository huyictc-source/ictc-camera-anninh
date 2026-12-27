"""
VLM Context Analyzer — AI Mo ta ngu canh su kien bang Tieng Viet.
Ho tro:
1. Google Gemini Vision API (gemini-2.5-flash / gemini-2.0-flash) qua REST API thuan.
2. Local / Self-hosted OpenAI-compatible Vision API (Ollama qwen2.5vl / llava / vLLM).
"""

import base64
from pathlib import Path
import requests
from app.config import settings

DEFAULT_PROMPT = (
    "Bạn là trợ lý AI trung tâm giám sát an ninh ICTC. "
    "Hãy quan sát ảnh camera này và mô tả thật ngắn gọn (tối đa 2 câu tiếng Việt, rõ ràng, khách quan): "
    "đối tượng là ai (giới tính, trang phục, vật mang theo nếu thấy) và đang làm gì hoặc có dấu hiệu bất thường nào không (như cầm ảnh giả mạo, lảng vảng, khói lửa). "
    "Không dùng markdown, không giải thích dài dòng."
)


def analyze_event_image(image_path: Path, event_type: str = "stranger", camera_name: str = "") -> tuple[bool, str]:
    if not image_path or not image_path.exists():
        return False, "Không tìm thấy ảnh bằng chứng."

    provider = settings.vlm_provider
    img_b64 = base64.b64encode(image_path.read_bytes()).decode("utf-8")
    context_prompt = f"{DEFAULT_PROMPT}\nNgữ cảnh: Camera '{camera_name}', loại cảnh báo '{event_type}'."

    if provider == "gemini":
        if not settings.vlm_api_key:
            return False, "Chưa cấu hình Gemini API Key."
        model = settings.vlm_model or "gemini-2.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={settings.vlm_api_key}"
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": context_prompt},
                        {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}},
                    ]
                }
            ],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 180},
        }
        try:
            resp = requests.post(url, json=payload, timeout=18)
            if not resp.ok:
                return False, f"Gemini API lỗi {resp.status_code}: {resp.text[:120]}"
            data = resp.json()
            text = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
                .strip()
            )
            return (True, text) if text else (False, "Gemini không trả về mô tả.")
        except Exception as e:
            return False, f"Lỗi gọi Gemini: {e}"

    # OpenAI-compatible / Ollama local endpoint
    endpoint = settings.vlm_endpoint or "http://127.0.0.1:11434/v1/chat/completions"
    model = settings.vlm_model or "qwen2.5vl:3b"
    headers = {"Content-Type": "application/json"}
    if settings.vlm_api_key:
        headers["Authorization"] = f"Bearer {settings.vlm_api_key}"
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": context_prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
                ],
            }
        ],
        "max_tokens": 180,
        "temperature": 0.2,
    }
    try:
        resp = requests.post(endpoint, json=payload, headers=headers, timeout=25)
        if not resp.ok:
            return False, f"VLM Endpoint lỗi {resp.status_code}: {resp.text[:120]}"
        text = resp.json()["choices"][0]["message"]["content"].strip()
        return (True, text) if text else (False, "VLM không trả về mô tả.")
    except Exception as e:
        return False, f"Lỗi gọi VLM Endpoint: {e}"
