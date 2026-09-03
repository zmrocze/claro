"""
Send system notifications using named prompts from a YAML config (Linux CLI).

Usage:
    uv run python -m notification.main <notification_name>
"""

import argparse
import asyncio
import logging
import os
import subprocess
from pathlib import Path

from platformdirs import user_config_dir

from notification.core import fire_notification
from os_interfaces.base import OSImplementations, get_os_implementations

logging.basicConfig(
  level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def _open_app_on_click(session_id: str) -> None:
  try:
    cmd = [
      "systemd-run",
      "--user",
      # CRITICAL: Prevent systemd from killing the app when xdg-open exits
      "-p",
      "KillMode=process",
    ]

    critical_vars = [
      "DISPLAY",
      "WAYLAND_DISPLAY",
      "XDG_CURRENT_DESKTOP",
      "DBUS_SESSION_BUS_ADDRESS",
      "XDG_DATA_DIRS",
      "PATH",
    ]

    for var in critical_vars:
      val = os.environ.get(var)
      if val:
        cmd.append(f"--setenv={var}={val}")

    cmd.extend(["xdg-open", f"claro://{session_id}"])

    subprocess.run(cmd, check=True, capture_output=True, text=True)
    logger.info(f"Opened app (xdg-open) with session_id: {session_id}")
  except subprocess.CalledProcessError as e:
    logger.error(
      f"systemd-run failed with code {e.returncode}, STDOUT: {e.stdout.strip()}, STDERR: {e.stderr.strip()}!"
    )
  except Exception as e:
    logger.error(f"Failed to open app: {e}")


async def main(os_impl: OSImplementations | None = None) -> None:
  parser = argparse.ArgumentParser(
    description="Send a system notification using a named prompt from the notification schedule config."
  )
  parser.add_argument(
    "notification_name",
    help="Name of the notification to trigger (must exist in notification_schedule.yaml)",
  )
  args = parser.parse_args()

  if os_impl is None:
    os_impl = get_os_implementations()

  config_path = (
    Path(user_config_dir("claro", ensure_exists=True)) / "notification_schedule.yaml"
  )

  done_event = asyncio.Event()

  session_id = await fire_notification(
    notification_name=args.notification_name,
    config_path=config_path,
    os_impl=os_impl,
    on_clicked=lambda: (_open_app_on_click(session_id), done_event.set()),
    on_dismissed=done_event.set,
  )

  logger.info("Waiting for notification interaction...")
  await done_event.wait()
  await asyncio.sleep(2)  # wait a moment for the app to open before exiting
  logger.info("Notification interaction complete, exiting")


if __name__ == "__main__":
  asyncio.run(main())
