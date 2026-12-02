import json
import os
import urllib.request

key = os.environ["GEMINI_API_KEY"]
models = [
    'gemini-3.5-flash',
    'gemini-3.5-flash-lite',
    'gemini-3.1-flash-lite',
    'gemini-3-flash-preview',
    'gemini-3.7-flash',
]

for m in models:
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={key}'
    req = urllib.request.Request(
        url,
        data=json.dumps({"contents": [{"parts": [{"text": "hi"}]}]}).encode(),
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            print(f"{m}: SUCCESS 200")
    except urllib.error.HTTPError as e:
        err = json.loads(e.read().decode())
        print(f"{m}: {e.code} - {err.get('error', {}).get('message', '')[:80]}")
    except Exception as e:
        print(f"{m}: {e}")
