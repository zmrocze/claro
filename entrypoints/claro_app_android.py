"""Android entrypoint for the packaged Claro app.

Injects Android OS interfaces into the shared pywebview+backend bootstrap.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from os_interfaces.android import setup_android_env

setup_android_env()

from entrypoints.claro_app_core import run_pywebview_app  # noqa: E402
from os_interfaces.base import OSImplementations  # noqa: E402
from os_interfaces.android import (  # noqa: E402
  AndroidManageKeys,
  AndroidNotificationManager,
  AndroidTimerManager,
)


def _frontend_path() -> Path:
  env_path = os.environ.get("CARLO_FRONTEND_PATH")
  if env_path:
    return Path(env_path)
  try:
    from android.storage import app_storage_path  # type: ignore

    return Path(app_storage_path()) / "app" / "frontend" / "dist"
  except Exception:
    return Path("/data/user/0/org.claro.claro/files/app/frontend/dist")


FRONTEND_PATH = _frontend_path()


def _get_session_id_from_intent() -> str | None:
  try:
    from jnius import autoclass  # type: ignore

    activity = autoclass("org.kivy.android.PythonActivity").mActivity
    if activity is not None:
      intent = activity.getIntent()
      if intent is not None:
        session_id = intent.getStringExtra("session_id")
        if session_id:
          return str(session_id)
  except Exception:
    logging.getLogger(__name__).exception("Failed to read session_id from intent")
  return None


def main() -> None:
  os_impl = OSImplementations(
    notification_manager_cls=AndroidNotificationManager,
    timer_manager_cls=AndroidTimerManager,
    manage_keys_cls=AndroidManageKeys,
  )

  _request_permissions()
  _test_notifications(os_impl)

  session_id = _get_session_id_from_intent()
  run_pywebview_app(frontend_path=FRONTEND_PATH, os_impl=os_impl, session_id=session_id)


def _request_permissions() -> None:
  """Request necessary Android permissions at runtime."""
  from android.permissions import request_permissions, Permission  # type: ignore
  from jnius import autoclass  # type: ignore
  import logging

  logger = logging.getLogger(__name__)

  def callback(permissions, results):
    if all(results):
      logger.info("All permissions granted")
    else:
      logger.warning(
        "Some permissions denied: %s",
        [p for p, r in zip(permissions, results) if not r],
      )

  perms = [Permission.POST_NOTIFICATIONS]

  # Check for SCHEDULE_EXACT_ALARM on Android 12+ (API 31+)
  BuildVersion = autoclass("android.os.Build$VERSION")
  logger.info(f"Android SDK_INT: {BuildVersion.SDK_INT}")
  if BuildVersion.SDK_INT >= 31:
    try:
      PythonActivity = autoclass("org.kivy.android.PythonActivity")
      Context = autoclass("android.content.Context")
      _AlarmManager = autoclass("android.app.AlarmManager")
      activity = PythonActivity.mActivity
      alarm_manager = activity.getSystemService(Context.ALARM_SERVICE)
      can_schedule = alarm_manager.canScheduleExactAlarms()
      logger.info(f"canScheduleExactAlarms: {can_schedule}")
      if not can_schedule:
        logger.warning("Exact alarm permission NOT granted.")
        if BuildVersion.SDK_INT >= 33:
          try:
            Intent = autoclass("android.content.Intent")
            Settings = autoclass("android.provider.Settings")
            Uri = autoclass("android.net.Uri")
            intent = Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM)
            intent.setData(Uri.parse(f"package:{activity.getPackageName()}"))
            activity.startActivity(intent)
            logger.info("Opened exact alarm settings.")
          except Exception:
            logger.exception("Failed to open exact alarm settings")
        else:
          logger.warning(
            "Please manually enable exact alarms in Settings > Apps > Special app access > Alarms & reminders"
          )
    except Exception:
      logger.exception("Failed to check exact alarm permission")

  try:
    request_permissions(perms, callback)
  except Exception:
    logger.exception("Failed to request permissions")


def _test_notifications(os_impl: OSImplementations) -> None:
  """Test notification scheduling on app launch."""
  import logging
  from datetime import datetime, timedelta
  from os_interfaces.base import TimerConfig, set_os_implementations
  from backend.config import AppConfig

  logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
  )
  logger = logging.getLogger(__name__)

  set_os_implementations(os_impl)
  timer_mgr = os_impl.timer_manager(app_name="claro")

  logger.info("TEST: Scheduling test notification in 2 minutes")
  try:
    trigger_time = datetime.now() + timedelta(minutes=2)
    logger.info(f"TEST: Current time: {datetime.now()}")
    logger.info(f"TEST: Trigger time: {trigger_time}")
    test_timer = TimerConfig(
      timing=trigger_time,
      command="claro-notification",
      args=["fes"],
      name="claro-notification",
    )
    timer_id = timer_mgr.schedule_timer(test_timer, appconfig=AppConfig)
    logger.info(f"TEST: Scheduled test notification with ID: {timer_id}")
    logger.info(f"TEST: Notification should fire at {trigger_time.isoformat()}")
  except Exception:
    logger.exception("TEST: Test notification scheduling failed")


if __name__ == "__main__":
  main()
