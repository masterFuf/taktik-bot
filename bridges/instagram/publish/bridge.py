"""Instagram publish bridge runtime class.

The one Instagram publisher of the desktop app: post, reel, carousel and story all go through
this bridge. It connects the device when the launcher asks for it, on the Instagram the launcher
read (`InstagramRunPhone`, as the automation and the scraping bridges hand it), and translates the
result into JSON events; the request is read, refused or run by the launcher the CLI and the Lab
call too, `run_instagram_publish` (`instagram.content.publish`). The config file carries
`deviceId`, `mediaPaths` (or `localPath`), `caption`, `hashtags`, `postType`, `packageName` and
`botUsername`.
"""

from __future__ import annotations

import signal

from taktik.core.shared.device.app_manager import AppService
from taktik.core.shared.device.connection import ConnectionService
from taktik.core.shared.diagnostics.run_halt import RunRefused
from bridges.common.network import send_run_refusal
from bridges.common.signal_handler import setup_signal_handlers
from bridges.instagram.common.ipc import _ipc, send_error, send_log, send_message, send_status


class DeviceConnectionFailed(RuntimeError):
    """The bridge could not connect the phone the launcher asked for."""


class InstagramPublishBridge:
    """Bridge for Instagram post/reel/carousel/story publishing."""

    def __init__(self, config: dict):
        self.config = config
        self.device_id = config.get("deviceId")
        self._connection = None
        self._stop_requested = False

        setup_signal_handlers(ipc=_ipc)
        signal.signal(signal.SIGTERM, self._shutdown)
        signal.signal(signal.SIGINT, self._shutdown)

    def _shutdown(self, signum, frame):
        self._stop_requested = True
        send_status("stopping", "Received shutdown signal")

    def _connected_phone(self, package_name):
        """The phone the launcher asks for once it has read the request, with the installed version
        of the Instagram it publishes on (a clone; None: the installed one), for the selectors."""
        from taktik.core.social_media.instagram.workflows.common.startup import InstagramRunPhone

        send_status("connecting", f"Connecting to device {self.device_id}...")
        connection = ConnectionService(self.device_id)
        self._connection = connection
        if not connection.connect():
            raise DeviceConnectionFailed("Failed to connect to device")
        app = AppService(connection, platform="instagram", package_override=package_name)
        return InstagramRunPhone(device_manager=connection.device_manager,
                                 installed_version=app.get_installed_version)

    def run(self) -> int:
        from taktik.core.social_media.instagram.workflows.publish.agent_handler import run_instagram_publish
        from taktik.core.social_media.instagram.workflows.publish.payload import PublishRequestError

        if not self.device_id:
            send_error("deviceId is required")
            return 1

        try:
            result = run_instagram_publish(
                self.config,
                device_id=self.device_id,
                connect=self._connected_phone,
                log=send_log,
                status=send_status,
            )
        except PublishRequestError as exc:
            send_error(str(exc))
            return 1
        except RunRefused as refused:
            # The launcher's door, once the phone is connected: nothing was opened nor published.
            send_run_refusal(refused, "Publish")
            return 1
        except DeviceConnectionFailed as exc:
            send_error(str(exc), "DEVICE_CONNECTION_FAILED")
            return 1
        finally:
            self._disconnect()

        if result.get("success"):
            send_message("status", status="completed", message=result.get("message", "Published"),
                         confirmed=bool(result.get("confirmed")))
            return 0
        send_error(result.get("message", "Publish failed"), result.get("error_type"))
        return 1

    def _disconnect(self) -> None:
        if self._connection is None:
            return
        try:
            self._connection.disconnect()
        except Exception as exc:  # noqa: BLE001 - the publication is over either way
            send_log("warning", f"Device disconnect failed: {exc}")
