"""One small interface to the model, so providers can be swapped with FERRY_PROVIDER.

All the hosted providers and Ollama speak the same chat-completions format.
"""
import json
import os
import re
import time
from typing import Protocol

import httpx
from pydantic import BaseModel

from . import config  # noqa: F401  (loads .env)

PROVIDERS = {
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEYS",
               "nvidia/nemotron-3.5-super-vl-120b-a12b"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEYS", "llama-3.3-70b-versatile"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEYS",
               "gemini-2.5-flash"),
    "ollama": ("http://localhost:11434/v1", None, "llama3.1"),
}
ATTEMPTS = 5


class ModelError(Exception):
    pass


class Reply(BaseModel):
    data: dict
    tokens_in: int = 0
    tokens_out: int = 0
    model: str = ""


class Model(Protocol):
    name: str

    def complete_json(self, system: str, user: str) -> Reply: ...


def parse_json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the reply")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("the reply is not a JSON object")
    return value


class ChatModel:
    def __init__(self, provider: str, model: str | None = None):
        if provider not in PROVIDERS:
            raise ModelError(f"Unknown model provider '{provider}'. Use one of: {', '.join(PROVIDERS)}.")
        self.base_url, key_name, default = PROVIDERS[provider]
        self.name = model or default
        keys = re.split(r"[,;\s]+", os.environ.get(key_name, "").strip("[] ")) if key_name else []
        self.keys = [k.strip("\"'") for k in keys if k.strip("\"'")]
        if key_name and not self.keys:
            raise ModelError(f"No API key. Add {key_name} to the .env file.")
        self._next = 0

    def complete_json(self, system: str, user: str) -> Reply:
        problem = "no attempt made"
        spent_in = spent_out = 0
        for attempt in range(ATTEMPTS):
            headers = {}
            if self.keys:
                headers["Authorization"] = f"Bearer {self.keys[self._next % len(self.keys)]}"
            try:
                response = httpx.post(
                    f"{self.base_url}/chat/completions", headers=headers, timeout=240,
                    json={"model": self.name, "temperature": 0, "max_tokens": 16000,
                          "messages": [{"role": "system", "content": system},
                                       {"role": "user", "content": user}]})
                if response.status_code in (429, 500, 502, 503, 504):
                    problem = f"the provider answered {response.status_code}"
                    self._next += 1
                elif response.status_code != 200:
                    raise ModelError(f"The model provider refused the request ({response.status_code}). "
                                     "Check the model name and API key.")
                else:
                    body = response.json()
                    usage = body.get("usage") or {}
                    spent_in += usage.get("prompt_tokens", 0)
                    spent_out += usage.get("completion_tokens", 0)
                    choice = body["choices"][0]
                    if choice.get("finish_reason") == "length":
                        # the same request would be cut off again, so do not retry it
                        raise ModelError("The model's reply was cut off at its length limit.")
                    data = parse_json(choice["message"].get("content"))
                    return Reply(data=data, tokens_in=spent_in, tokens_out=spent_out, model=self.name)
            except httpx.HTTPError as err:
                problem = f"could not reach the provider ({type(err).__name__})"
                self._next += 1
            except (ValueError, KeyError, IndexError) as err:
                problem = f"the reply could not be read ({err})"
            if attempt < ATTEMPTS - 1:
                time.sleep(min(2 ** attempt, 15))
        raise ModelError(f"The model did not give a usable answer after {ATTEMPTS} tries: {problem}.")


class ScriptedModel:
    """Replays saved replies. Used by tests and the crash checks, so they cost nothing."""
    name = "scripted"

    def __init__(self, replies: list[dict]):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def complete_json(self, system: str, user: str) -> Reply:
        self.prompts.append(system + "\n" + user)
        index = min(len(self.prompts) - 1, len(self.replies) - 1)
        return Reply(data=self.replies[index], tokens_in=100, tokens_out=50, model=self.name)


def default_model() -> Model:
    provider = os.environ.get("FERRY_PROVIDER") or "nvidia"
    if provider == "scripted":
        with open(os.environ["FERRY_SCRIPT"], encoding="utf-8") as fh:
            return ScriptedModel(json.load(fh))
    return ChatModel(provider, os.environ.get("FERRY_MODEL") or None)
