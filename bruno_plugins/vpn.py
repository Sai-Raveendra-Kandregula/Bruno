import asyncio
import asyncio.subprocess as sp
import os

from bruno_plugins.base import StreamWriter, bruno_command

vpn_process: sp.Process | None = None


@bruno_command("vpn-connect")
async def connect_to_vpn(cmd: str, writer: StreamWriter):
    global vpn_process

    if vpn_process is not None and vpn_process.returncode is None:
        return "VPN Process is already running."

    vpn_portal = os.getenv("BRUNO_VPN_PORTAL")
    vpn_username = os.getenv("BRUNO_VPN_USERNAME")
    vpn_password = os.getenv("BRUNO_VPN_PASSWORD")

    if vpn_portal is None:
        return "VPN Portal info is not set. Please set BRUNO_VPN_PORTAL in the environment."

    if vpn_username is None or vpn_password is None:
        return "VPN Credentials not set in Environment. Please set BRUNO_VPN_USERNAME and BRUNO_VPN_PASSWORD in the environment."

    await writer.writeline(
        f"Initiating VPN connection to {vpn_portal} as user '{vpn_username}'..."
    )

    vpn_process = await sp.create_subprocess_exec(
        "openconnect",
        "--protocol=gp",
        vpn_portal,
        "-u",
        vpn_username,
        "--passwd-on-stdin",
        "--script=/usr/share/vpnc-scripts/vpnc-script",
        "--csd-wrapper=/usr/local/bin/hipreport.sh",
        stdin=sp.PIPE,
        stdout=sp.PIPE,
        stderr=sp.STDOUT,
    )

    connected = False
    timeout = 30

    # 1. Send password with newline and drain buffer
    if not vpn_process.stdin:
        return "Unable to open stdin to VPN process."

    vpn_process.stdin.write(f"{vpn_password}\n".encode())
    await vpn_process.stdin.drain()

    # 2. Internal loop to read startup logs blocking line-by-line
    async def monitor_startup():
        nonlocal connected
        while True:
            if not vpn_process or not vpn_process.stdout:
                break
            line_bytes = await vpn_process.stdout.readline()
            if not line_bytes:  # Process exited prematurely or stream closed
                break

            line = line_bytes.decode("utf-8", errors="replace").rstrip()
            print(f"[VPN Init Log] {line}")
            # Relay log line live to CLI
            await writer.writeline(line)

            # Check for OpenConnect / GlobalProtect success signature
            if (
                "Configured as" in line
                or "Connected as" in line
                or "Connected tun" in line
                or "ESP session established" in line
                or ("connected" in line.lower() and "ssl" in line.lower())
            ):
                connected = True
                break

            # Check for immediate explicit failures
            if (
                "Authentication failed" in line
                or "Failed to connect" in line
                or "Failed to complete" in line
                or "Login failed" in line
                or "Unknown error" in line
            ):
                connected = False
                break

    # 3. Wait for startup logic with a hard timeout limit
    try:
        await asyncio.wait_for(monitor_startup(), timeout=timeout)
    except asyncio.TimeoutError:
        await writer.writeline(f"[ERROR] Connection timed out after {timeout} seconds!")
        connected = False

    # 4. Handle Failure: Kill process if not connected
    if not connected or vpn_process.returncode is not None:
        await writer.writeline(
            "[FAILED] VPN connection could not be established. Terminating process..."
        )
        try:
            vpn_process.kill()
            _ = await vpn_process.wait()
        except ProcessLookupError:
            pass  # Process already ended
        return (
            f"Failed to connect to VPN : Process exited with {vpn_process.returncode}"
        )

    # 5. Handle Success: Detach stream reader to background
    await writer.writeline("[SUCCESS] VPN connected successfully!")

    async def drain_stdout(stream: asyncio.StreamReader):
        """Continuously discard stdout so the OS pipe buffer never fills up."""
        while True:
            line = await stream.readline()
            if not line:
                break

    # Run stream drainer in the event loop background
    if vpn_process.stdout:
        _ = asyncio.create_task(drain_stdout(vpn_process.stdout))

    return "VPN Connection Established."


@bruno_command("vpn-disconnect")
async def disconnect_vpn(cmd: str, writer: StreamWriter):
    global vpn_process
    if vpn_process is None or vpn_process.returncode is not None:
        return "VPN is not connected."
    await writer.writeline("Disconnecting VPN...")
    try:
        vpn_process.terminate()
        try:
            _ = await asyncio.wait_for(vpn_process.wait(), timeout=5.0)
        except asyncio.TimeoutError:
            vpn_process.kill()
            _ = await vpn_process.wait()
        return "VPN disconnected successfully."
    except Exception as e:
        return f"Error disconnecting VPN: {e}"


@bruno_command("vpn-status")
async def status_vpn(cmd: str):
    global vpn_process
    if vpn_process is not None and vpn_process.returncode is None:
        return f"VPN is running (PID: {vpn_process.pid})"
    return "VPN is not running."

