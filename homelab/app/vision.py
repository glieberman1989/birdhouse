"""Ask a private Ollama vision model."""
import base64
import json
import urllib.request


PROMPT = """Inspect the photograph. Is an actual bird visible anywhere?
Describe physical evidence briefly (under 20 words). Use bird only if you see
a bird with distinctive anatomy such as head, beak, feathers, feet or wings.
Use empty for a scene with no animal. Fixed grids, patches of light, shadows,
reflections or wooden walls alone do not count. Use other only for a visible
non-bird animal and uncertain if inconclusive."""
LABELS = ("empty", "uncertain", "other", "bird")
SCHEMA = {
    "type": "object",
    "properties": {
        "observation": {"type": "string"},
        "label": {"type": "string", "enum": list(LABELS)},
    },
    "required": ["observation", "label"],
}


def predict(image: bytes, model: str, endpoint: str) -> dict:
    payload = {
        "model": model, "stream": False, "keep_alive": "30s", "format": SCHEMA,
        "options": {"temperature": 0, "num_predict": 200},
        "messages": [{"role": "user", "content": PROMPT,
                      "images": [base64.b64encode(image).decode("ascii")]}],
    }
    request = urllib.request.Request(endpoint.rstrip("/") + "/api/chat",
                                     data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=150) as response:
        result = json.load(response)
    answer = json.loads(result["message"]["content"])
    if answer.get("label") not in LABELS or not isinstance(answer.get("observation"), str):
        raise ValueError("Invalid model response")
    return answer
