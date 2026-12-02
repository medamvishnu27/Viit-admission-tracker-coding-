from google import genai
from app.config import get_settings

client = genai.Client(api_key=get_settings().google_api_key)
for m in client.models.list():
    actions = getattr(m, "supported_actions", None) or []
    if "generateContent" in actions:
        print(m.name.replace("models/", ""))