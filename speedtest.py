import os, time
from dotenv import load_dotenv
from google import genai

load_dotenv()
client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))

for model in ["models/gemini-2.5-flash", "models/gemini-3.5-flash-lite", "models/gemini-3.8-flash"]:
    t = time.time()
    try:
        r = client.models.generate_content(model=model, contents="Reply with the single word: ready")
        print(f"{model}: {time.time() - t:.1f}s -> {r.text.strip()[:30]}")
    except Exception as e:
        print(f"{model}: FAILED after {time.time() - t:.1f}s -> {str(e)[:150]}")

t = time.time()
try:
    i = client.interactions.create(model="models/gemini-3.5-flash-lite", input="Reply with the single word: ready")
    print(f"interactions API: {time.time() - t:.1f}s")
except Exception as e:
    print(f"interactions API: FAILED after {time.time() - t:.1f}s -> {str(e)[:150]}")