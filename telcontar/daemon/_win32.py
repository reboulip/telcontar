"""Windows-only IPC: the named pipe with an owner-only DACL, the identity check, the WMI launch.

The whole module body is under ``if sys.platform == "win32"``, so type checkers on Linux skip it
and nothing imports pywin32 elsewhere. Ported from the POC-6 spike (``g0-spikes`` tag), which ran
in CI on a Windows runner. It cannot run in the Linux dev container: ``tests/daemon/test_windows.py``
runs on ``ci-windows.yml``.
"""

from __future__ import annotations

import sys

if sys.platform == "win32":
    import asyncio
    import ctypes
    import logging
    import os
    import subprocess
    from collections.abc import Awaitable, Callable
    from typing import Any

    from telcontar.daemon import protocol

    logger = logging.getLogger(__name__)

    Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]

    PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
    CONNECT_TIMEOUT = 5.0

    def current_user_sid() -> str:
        import win32api
        import win32security

        token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(), win32security.TOKEN_QUERY
        )
        sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        return str(win32security.ConvertSidToStringSid(sid))

    def in_job_object() -> bool:
        import win32api
        import win32job

        return bool(win32job.IsProcessInJob(win32api.GetCurrentProcess(), None))

    def _owner_only_security_attributes() -> Any:
        """SECURITY_ATTRIBUTES whose DACL has one ACE: full access for the current user SID."""
        import ntsecuritycon
        import win32security

        sid = win32security.ConvertStringSidToSid(current_user_sid())
        dacl = win32security.ACL(256)  # the 64-byte default is tight
        dacl.AddAccessAllowedAce(win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, sid)
        descriptor = win32security.SECURITY_DESCRIPTOR()
        descriptor.SetSecurityDescriptorDacl(1, dacl, 0)
        attributes = win32security.SECURITY_ATTRIBUTES()
        attributes.SECURITY_DESCRIPTOR = descriptor
        return attributes

    async def serve_pipe(address: str, handler: Handler) -> Callable[[], None]:
        """Proactor pipe server with an explicit DACL.

        asyncio's PipeServer passes NULL security attributes (the default DACL lets Everyone read),
        so its handle factory is overridden. This relies on private CPython API: the POC-6 spike
        pinned it on 3.12 and 3.13, and the Windows CI job runs it on every change.
        """
        from asyncio import windows_events, windows_utils

        import _winapi
        import win32pipe

        attributes = _owner_only_security_attributes()

        class OwnerOnlyPipeServer(windows_events.PipeServer):  # type: ignore[misc]
            def _server_pipe_handle(self, first: bool) -> Any:
                if self.closed():
                    return None
                flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
                if first:
                    flags |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
                handle = win32pipe.CreateNamedPipe(
                    self._address,
                    flags,
                    win32pipe.PIPE_TYPE_BYTE
                    | win32pipe.PIPE_READMODE_BYTE
                    | win32pipe.PIPE_WAIT
                    | PIPE_REJECT_REMOTE_CLIENTS,
                    win32pipe.PIPE_UNLIMITED_INSTANCES,
                    windows_utils.BUFSIZE,
                    windows_utils.BUFSIZE,
                    0,
                    attributes,
                )
                pipe = windows_utils.PipeHandle(handle.Detach())
                self._free_instances.add(pipe)
                return pipe

        def factory() -> asyncio.StreamReaderProtocol:
            reader = asyncio.StreamReader(limit=protocol.MAX_LINE)
            return asyncio.StreamReaderProtocol(reader, handler)

        loop = asyncio.get_running_loop()
        original = windows_events.PipeServer
        # start_serving_pipe builds the server before its first await, so the swap is not
        # observable by another task.
        windows_events.PipeServer = OwnerOnlyPipeServer  # type: ignore[misc]
        try:
            [server] = await loop.start_serving_pipe(factory, address)  # type: ignore[attr-defined]
        finally:
            windows_events.PipeServer = original  # type: ignore[misc]
        return server.close  # type: ignore[no-any-return]

    def verify_server_identity(pipe_handle: int) -> None:
        """Refuse a pipe whose server process does not run as this user.

        The server's process token is compared, not the pipe owner: an elevated daemon owns its
        pipe as BUILTIN\\Administrators, and the comparison would fail on a CI runner. When the
        token cannot be read, refuse too: this is a trust check, so it fails closed.
        """
        import pywintypes
        import win32api
        import win32con
        import win32pipe
        import win32security

        try:
            pid = win32pipe.GetNamedPipeServerProcessId(pipe_handle)
            process = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            token = win32security.OpenProcessToken(process, win32security.TOKEN_QUERY)
            sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
            owner = win32security.ConvertSidToStringSid(sid)
        except pywintypes.error as exc:
            raise PermissionError(f"cannot tell who runs the daemon: {exc}") from exc
        if owner != current_user_sid():
            raise PermissionError("the daemon pipe is served by another user")

    async def connect_pipe(address: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """Raise ``OSError`` when nothing listens (``connect_pipe`` retries while the pipe is busy,
        hence the timeout), ``PermissionError`` when another user serves it."""
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=protocol.MAX_LINE)
        proto = asyncio.StreamReaderProtocol(reader)
        async with asyncio.timeout(CONNECT_TIMEOUT):
            transport, _ = await loop.create_pipe_connection(lambda: proto, address)  # type: ignore[attr-defined]
        pipe = transport.get_extra_info("pipe")
        try:
            verify_server_identity(pipe.fileno())
        except PermissionError:
            transport.close()
            raise
        return reader, asyncio.StreamWriter(transport, proto, reader, loop)

    def start_through_wmi(command: list[str], cwd: str) -> None:
        """``Win32_Process.Create``: the new process belongs to WMI, not to the caller's Job Object.

        It does not inherit the caller's environment, hence everything travels on the command line.
        """
        import win32com.client

        service = win32com.client.GetObject("winmgmts:root\\cimv2")
        startup = service.Get("Win32_ProcessStartup").SpawnInstance_()
        startup.ShowWindow = 0
        process_class = service.Get("Win32_Process")
        params = process_class.Methods_("Create").InParameters.SpawnInstance_()
        params.CommandLine = subprocess.list2cmdline(command)
        params.CurrentDirectory = cwd
        params.ProcessStartupInformation = startup
        result = process_class.ExecMethod_("Create", params)
        if result.ReturnValue != 0:
            raise OSError(f"Win32_Process.Create returned {result.ReturnValue}")

    def end_others(program: str) -> int:
        """End every other process of this user that runs ``program``; how many were ended."""
        import win32api
        import win32con
        import win32process
        from win32api import error as refused  # pywintypes.error

        wanted, ended = os.path.normcase(program), 0
        rights = win32con.PROCESS_QUERY_LIMITED_INFORMATION | win32con.PROCESS_TERMINATE
        for pid in win32process.EnumProcesses():
            if pid in (0, os.getpid()):
                continue
            try:
                process = win32api.OpenProcess(rights, False, pid)
            except refused:
                continue  # another user's, the system's, or gone
            name = ctypes.create_unicode_buffer(32768)
            size = ctypes.c_ulong(len(name))
            found = ctypes.windll.kernel32.QueryFullProcessImageNameW(
                ctypes.c_void_p(int(process)), 0, name, ctypes.byref(size)
            )
            if found and os.path.normcase(name.value) == wanted:
                try:
                    win32api.TerminateProcess(process, 0)
                    ended += 1
                except refused:
                    logger.warning("process %s could not be ended", pid)
        return ended

    def launch(
        command: list[str], cwd: str, options: dict[str, Any]
    ) -> tuple[subprocess.Popen[bytes] | None, str]:
        """Start the daemon detached. Return ``(process, how)``; ``process`` is None after WMI."""
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        if not in_job_object():
            return subprocess.Popen(command, creationflags=flags, **options), "detached"
        try:
            breakaway = flags | subprocess.CREATE_BREAKAWAY_FROM_JOB
            return subprocess.Popen(command, creationflags=breakaway, **options), "breakaway"
        except PermissionError:  # the enclosing Job Object forbids breakaway
            pass
        try:
            start_through_wmi(command, cwd)
            return None, "wmi"
        except Exception:  # WMI can be blocked by policy or by endpoint protection
            logger.warning("WMI launch failed; starting inside the job", exc_info=True)
        return subprocess.Popen(command, creationflags=flags, **options), "inside-job"
