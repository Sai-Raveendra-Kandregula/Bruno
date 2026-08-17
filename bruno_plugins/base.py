import inspect
from collections.abc import Awaitable, Callable
from typing import Any


class StreamWriter:
    """Interface provided to commands to stream live running output to the CLI."""

    def __init__(self, write_func: Callable[[str], Awaitable[None]]):
        self._write_func = write_func

    async def write(self, data: str) -> None:
        """Stream raw text to the client."""
        await self._write_func(str(data))

    async def writeline(self, line: str = "") -> None:
        """Stream a line of text (ensuring a trailing newline) to the client."""
        text = str(line)
        if not text.endswith("\n"):
            text += "\n"
        await self._write_func(text)


plugin_callbacks: dict[str, Callable[..., Awaitable[Any]]] = {}


def get_commands():
    return plugin_callbacks


def bruno_command(trigger: str):
    def wrapper(func: Callable[..., Awaitable[Any]]):
        plugin_callbacks[trigger] = func
        return func

    return wrapper


async def invoke_command(cmd_name: str, full_cmd: str, writer: StreamWriter) -> Any:
    """Invokes a command callback, injecting StreamWriter if accepted by the callback."""
    if cmd_name not in plugin_callbacks:
        raise KeyError(f"Command '{cmd_name}' not found")

    func = plugin_callbacks[cmd_name]
    sig = inspect.signature(func)
    params_count = len(sig.parameters)

    if params_count == 0:
        return await func()
    elif params_count == 1:
        param_name = list(sig.parameters.keys())[0]
        if param_name == "writer":
            return await func(writer)
        return await func(full_cmd)
    else:
        return await func(full_cmd, writer)

