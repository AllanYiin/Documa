"""Optional MCP server wrapper for Documa tools."""

import functools
import json
import os
import sys
import threading
import time
from typing import Any

from documa.interfaces.tool_catalog import TOOL_SPECS
from documa.interfaces.tool_profiles import allowed_tool_names
from documa.interfaces.tool_spec import ToolSpec


def _register_tool(mcp: Any, spec: ToolSpec) -> None:
    handler = spec.handler()
    signature = spec.mcp_signature(handler)

    @functools.wraps(handler)
    def invoke(**kwargs: Any) -> str:
        # The text response already contains the complete JSON payload.
        return json.dumps(handler(**kwargs), ensure_ascii=False, separators=(",", ":"))

    invoke.__name__ = spec.name
    invoke.__doc__ = spec.mcp_description
    invoke.__signature__ = signature
    invoke.__annotations__ = {
        **{name: parameter.annotation for name, parameter in signature.parameters.items()},
        "return": str,
    }
    mcp.tool(structured_output=False)(invoke)


def create_mcp_server(profile: str | None = None) -> Any:
    active_profile = (profile or os.environ.get("DOCUMA_MCP_PROFILE") or "admin").casefold()
    allowed = allowed_tool_names(active_profile)

    # A configured catalog is compiled once when the MCP process starts.  Do
    # not create .documa state for users who have not opted into skill roots.
    try:
        from documa.skills.store import config_path, ensure_skill_store

        if config_path().exists():
            ensure_skill_store(refresh=True)
    except (OSError, ValueError):
        # Discovery must remain available so the status/admin tools can report
        # the broken configuration instead of preventing the server from booting.
        pass

    try:
        # MCP 2 renamed FastMCP to MCPServer while retaining the server API
        # Documa uses (tool registration, discovery, and stdio transport).
        from mcp.server.mcpserver import MCPServer as MCPServerClass
    except ImportError:
        try:
            from mcp.server.fastmcp import FastMCP as MCPServerClass
        except ImportError as exc:  # pragma: no cover - broken or incomplete installation
            raise RuntimeError("Install or repair Documa to run the MCP server: pip install --upgrade documa") from exc

    mcp = MCPServerClass(
        "Documa",
        instructions=(
            "Use Documa for large PDFs, long documents, document QA, evidence search, "
            "citations, source-grounded summaries, and bounded dynamic skill loading. Parse files into Documa IR, "
            "search progressive document blocks first, then read selected blocks instead of "
            "loading whole documents into context."
        ),
    )

    for spec in sorted(TOOL_SPECS, key=lambda spec: spec.mcp_order if spec.mcp_order is not None else -1):
        if spec.mcp_order is not None and spec.name in allowed:
            _register_tool(mcp, spec)
    mcp.documa_profile = active_profile

    return mcp


def _stdin_pipe_broken_windows(stdin_fd: int | None = None) -> bool:
    """Non-consuming probe: has the host's end of the stdin pipe gone away?

    PeekNamedPipe never removes data, so it is safe to call while the MCP
    transport is concurrently reading stdin. Only definitive broken-pipe
    errors count as disconnects; MCP 2.x may temporarily divert fd 0 to NUL,
    where PeekNamedPipe fails with ERROR_INVALID_FUNCTION even though the
    original transport pipe is still healthy.
    """
    import ctypes
    import msvcrt

    kernel32 = ctypes.windll.kernel32
    fd = sys.stdin.fileno() if stdin_fd is None else stdin_fd
    try:
        handle = msvcrt.get_osfhandle(fd)
    except OSError:
        return False
    if kernel32.GetFileType(ctypes.c_void_p(handle)) != 3:  # FILE_TYPE_PIPE
        return False
    available = ctypes.c_ulong(0)
    ok = kernel32.PeekNamedPipe(ctypes.c_void_p(handle), None, 0, None, ctypes.byref(available), None)
    if ok:
        return False
    return kernel32.GetLastError() in {109, 233}  # ERROR_BROKEN_PIPE / ERROR_PIPE_NOT_CONNECTED


def install_stdio_exit_watchdog(poll_seconds: float = 2.0) -> bool:
    """Exit the process when the stdio host disappears (orphan guard).

    MCP-over-stdio contract: the server's lifetime is bounded by the client
    that spawned it. On abrupt host termination the transport read loop does
    not always observe EOF (seen on Windows), stranding documa-mcp processes
    that keep serving the code they were started with and lock the console
    script against reinstalls. The watchdog detects the dead peer without
    consuming transport bytes: PeekNamedPipe on Windows, POLLHUP/POLLERR on
    POSIX. Returns False when stdin is not a pipe (interactive/manual runs),
    in which case no watchdog is installed.
    """
    try:
        stdin_fd = sys.stdin.fileno()
    except (OSError, ValueError, AttributeError):
        return False

    if os.name == "nt":
        import ctypes
        import msvcrt

        FILE_TYPE_PIPE = 3
        handle = msvcrt.get_osfhandle(stdin_fd)
        if ctypes.windll.kernel32.GetFileType(ctypes.c_void_p(handle)) != FILE_TYPE_PIPE:
            return False
        try:
            # MCP SDK 2.x claims the stdio wire through a private duplicate and
            # diverts fd 0 to NUL while the transport is active. Keep our own
            # duplicate of the original pipe so the watchdog observes the host
            # connection rather than the SDK's fd-0 diversion.
            watched_stdin_fd = os.dup(stdin_fd)
        except OSError:
            return False

        def watch() -> None:
            while not _stdin_pipe_broken_windows(watched_stdin_fd):
                time.sleep(poll_seconds)
            try:
                os.close(watched_stdin_fd)
            except OSError:
                pass
            os._exit(0)

    else:
        import select

        if not hasattr(select, "poll"):  # pragma: no cover - exotic platforms
            return False
        poller = select.poll()
        # Event mask 0: POLLHUP/POLLERR are always reported, POLLIN never is,
        # so normal transport traffic cannot trip the watchdog.
        poller.register(stdin_fd, 0)

        def watch() -> None:
            while True:
                events = poller.poll(int(poll_seconds * 1000))
                if any(flags & (select.POLLHUP | select.POLLERR) for _, flags in events):
                    os._exit(0)

    threading.Thread(target=watch, daemon=True, name="documa-mcp-stdio-watchdog").start()
    return True


def main() -> None:
    from documa.interfaces.mcp_lifecycle import start_install_shutdown_watchdog

    registration = start_install_shutdown_watchdog()
    if registration is None:
        raise SystemExit("A Documa install is in progress; refusing to start documa-mcp.")
    try:
        install_stdio_exit_watchdog()
        create_mcp_server().run()
    finally:
        registration.close()


if __name__ == "__main__":
    main()
