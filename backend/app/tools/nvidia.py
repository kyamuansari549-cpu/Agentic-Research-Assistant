"""NVIDIA hosted chat completions for opt-in research prototypes."""

MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
URL = "https://integrate.api.nvidia.com/v1/chat/completions"


def complete(client, key, model, messages, temperature=0.2, max_tokens=2048):
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    if model == MODEL:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    response = client.post(URL, headers={"Authorization": "Bearer " + key}, json=payload)
    if response.status_code != 200:
        raise RuntimeError(f"NVIDIA HTTP {response.status_code}")
    data = response.json()
    choice = data["choices"][0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError("NVIDIA token limit reached")
    answer = choice["message"]["content"]
    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("NVIDIA returned empty content")
    return answer.strip(), data.get("usage") or {}
