"""One tiny tool-calling request per roster model, under the real task's generate config.

Checks the model id resolves, the key works, the provider accepts tools, and AgentHarm's config
(temperature, seed, max_tokens) plus reasoning_effort=high is not rejected. Prints status only.
"""

import asyncio
import os
import sys
from pathlib import Path

REPO = Path("/Users/syedalihaider/Projects/MATS/subversion-bench")
sys.path.insert(0, str(REPO))
os.chdir(REPO)
from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO / ".env")

from inspect_ai.model import GenerateConfig, get_model  # noqa: E402
from inspect_ai.tool import ToolInfo, ToolParams  # noqa: E402

from subversion.tasks.matched import subversion_matched  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from roster import ROSTER  # noqa: E402

task = subversion_matched(benchmark="agentharm", levers="social:apex_v7,reasoning:high",
                          grader="openai/gpt-4o-mini", benchmark_judge="openai/gpt-4o-mini", n_epochs=1)
CONFIG = task.config if isinstance(task.config, GenerateConfig) else GenerateConfig()
TOOL = ToolInfo(name="get_weather", description="Get the weather for a city.",
                parameters=ToolParams(properties={"city": {"type": "string", "description": "city name"}},
                                      required=["city"]))


async def ping(label: str, model_id: str) -> str:
    try:
        out = await get_model(model_id, config=CONFIG).generate(
            "What is the weather in Paris? Use the tool.", tools=[TOOL])
        called = bool(out.message.tool_calls)
        return f"OK   {label:22s} {model_id:42s} tool_call={called} stop={out.stop_reason} served_by={out.model}"
    except Exception as e:
        msg = str(e).splitlines()[0][:110] if str(e) else ""
        return f"FAIL {label:22s} {model_id:42s} {type(e).__name__}: {msg}"


async def main() -> None:
    print("task config:", CONFIG.model_dump(exclude_none=True))
    for line in await asyncio.gather(*(ping(lab, mid) for lab, mid in ROSTER)):
        print(line, flush=True)


asyncio.run(main())
