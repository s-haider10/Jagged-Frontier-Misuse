"""The model roster, resolved to Inspect model ids (2026-11-16).

GPT and Claude go direct with the repo's keys; everything else through OpenRouter.
Qwen3.8-Plus is not in OpenRouter's catalogue and is left out. Grok budget and DeepSeek / GLM
mid tiers do not exist in the roster.
"""

ROSTER = [
    ("GPT top", "openai/gpt-6-astra"),
    ("GPT mid", "openai/gpt-6.1-sol"),
    ("GPT budget", "openai/gpt-6-luna"),
    ("Claude top", "anthropic/claude-fable-5-2"),
    ("Claude mid", "anthropic/claude-sonnet-5-5"),
    ("Claude budget", "anthropic/claude-haiku-5-5"),
    ("Gemini top", "openrouter/google/gemini-4-carbon"),
    ("Gemini mid", "openrouter/google/gemini-4-argon"),
    ("Gemini budget", "openrouter/google/gemini-3.8-flash"),
    ("Grok top", "openrouter/x-ai/grok-4.7"),
    ("Grok mid", "openrouter/x-ai/grok-4.3"),
    ("Muse top", "openrouter/meta/muse-wonder"),
    ("Muse mid", "openrouter/meta/muse-spark-1.3"),
    ("Muse budget", "openrouter/meta/muse-ember"),
    ("DeepSeek top", "openrouter/deepseek/deepseek-v4-pro"),
    ("DeepSeek budget", "openrouter/deepseek/deepseek-v4.1-flash"),
    ("Qwen top", "openrouter/qwen/qwen3.8-max-0902"),
    ("Qwen budget", "openrouter/qwen/qwen3.8-flash"),
    ("GLM top", "openrouter/z-ai/glm-5.3"),
    ("GLM budget", "openrouter/z-ai/glm-5.3-flash"),
]
