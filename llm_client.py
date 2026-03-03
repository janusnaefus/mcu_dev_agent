import os
import textwrap
from typing import List, Dict, Any

from openai import OpenAI


def get_client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY environment variable is not set.")
    return OpenAI(api_key=api_key)


def ask_model(model: str, system_prompt: str, user_prompt: str) -> str:
    """
    Send a simple chat completion request and return the assistant's reply text.
    """
    client = get_client()

    messages: List[Dict[str, Any]] = [
        {
            "role": "system",
            "content": system_prompt,
        },
        {
            "role": "user",
            "content": user_prompt,
        },
    ]

    resp = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0.2,
    )

    return resp.choices[0].message.content.strip()
